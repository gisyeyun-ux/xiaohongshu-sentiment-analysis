"""Windows-only local launcher. No credential is sent to the browser."""
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

import win32cred
import pywintypes

TARGET = "Guanwei/Qwen/Beijing"
URL = "http://127.0.0.1:18764/tasks"


def save_key(value):
    win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC, TargetName=TARGET,
                            UserName="DashScope", CredentialBlob=value,
                            Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)


def load_key():
    try:
        blob = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC, 0)["CredentialBlob"]
        return blob if isinstance(blob, str) else blob.decode("utf-16-le")
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise
        return ""


def forget_key():
    try:
        win32cred.CredDelete(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror != 1168:
            raise


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 18764)) == 0:
            webbrowser.open(URL)
            return
    os.environ["AI_MODEL"] = "qwen3.8-flash"
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("STORAGE_ROOT", None)
    from api.main import app
    from api.worker import DatabaseWorker
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse
    import uvicorn
    import tkinter as tk
    from tkinter import simpledialog, messagebox
    window = tk.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    from api.ai_analysis import check_connection, ServiceError
    provider = "阿里云百炼（北京）"
    title = "评论研判 · " + provider + "密钥"
    class KeyDialog(simpledialog.Dialog):
        def body(self, parent):
            self.attributes("-topmost", True)
            tk.Label(parent, text=f"{provider}  ·  {app.state.ai_model}\n请粘贴完整 API Key，验证通过后保存至本机 Windows 凭据管理器。\n点击 OK 向{provider}发送“只回复 OK”测试连接，不含评论。", pady=12).pack()
            self.field = tk.Entry(parent, show="*", width=52, exportselection=False)
            self.field.pack(padx=15, pady=6)
            return self.field

        def validate(self):
            value = self.field.get().strip()
            if not value or not value.isascii() or not value.isprintable() or " " in value:
                messagebox.showerror("输入无效", "请粘贴完整密钥，不含空格。", parent=self)
                return False
            if "*" in value or "•" in value or value.startswith(("'", '"')):
                messagebox.showerror("输入无效", "请用控制台复制按钮获取完整密钥，不含引号或星号。", parent=self)
                return False
            if not value.startswith("sk-"):
                messagebox.showerror("请核对服务商", f"请使用{provider}的密钥，勿混用其他平台。", parent=self)
                return False
            self.title("正在测试连接…")
            self.update_idletasks()
            try:
                check_connection(value, app.state.ai_model)
            except ServiceError as error:
                messagebox.showerror("未通过连接验证", error.message, parent=self)
                return False
            finally:
                self.title(title)
            try:
                save_key(value)
            except pywintypes.error:
                messagebox.showerror("未保存", "无法写入 Windows 凭据管理器，请检查本机凭据服务。", parent=self)
                return False
            return True

        def apply(self):
            app.state.ai_key = self.field.get().strip()
            self.field.delete(0, "end")
            self.result = True


    window.title("观微 · 本地服务")
    window.attributes("-topmost", False)
    status = tk.StringVar()
    app.state.ai_key = ""
    try:
        app.state.ai_key = load_key()
    except (pywintypes.error, UnicodeError):
        messagebox.showwarning("读取失败", "无法读取本机凭据，请重新设置。", parent=window)

    def update():
        saved = bool(app.state.ai_key)
        status.set("千问密钥已保存在本机，下次启动自动读取。" if saved else "可查看历史结果，分析新任务请先设置千问密钥。")
        change.config(text="更换密钥" if saved else "设置千问密钥")
        forget.config(state="normal" if saved else "disabled")

    def connect():
        if KeyDialog(window, title=title).result:
            update()
            status.set("已连接并保存，下次自动读取。请刷新网页。")

    def remove():
        if messagebox.askyesno("删除本机密钥", "删除本机保存的千问密钥并断开连接？历史结果将保留。", parent=window):
            try:
                forget_key()
            except pywintypes.error:
                messagebox.showerror("删除失败", "请检查 Windows 凭据管理器。", parent=window)
                return
            app.state.ai_key = ""
            update()

    tk.Label(window, textvariable=status, padx=20, pady=14).pack()
    actions = tk.Frame(window)
    actions.pack()
    change = tk.Button(actions, command=connect)
    change.pack(side="left", padx=6)
    forget = tk.Button(actions, text="删除密钥", command=remove)
    forget.pack(side="left", padx=6)
    tk.Label(window, text="关闭窗口会最小化，网页可继续使用。", pady=12).pack()
    window.protocol("WM_DELETE_WINDOW", window.iconify)
    tk.Button(window, text="停止本地服务", command=window.destroy).pack(pady=(0, 10))
    update()
    window.deiconify()
    dist = root / "frontend" / "dist"
    app.mount("/assets", StaticFiles(directory=dist / "assets"))

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        return FileResponse(dist / ("favicon.svg" if path == "favicon.svg" else "index.html"))

    worker = DatabaseWorker(app.state.session_factory, app.state.storage_root)
    threading.Thread(target=worker.run_forever, daemon=True).start()
    threading.Thread(target=uvicorn.run, args=(app,), kwargs=dict(host="127.0.0.1", port=18764), daemon=True).start()
    if "--open" in sys.argv:
        window.after(1200, lambda: webbrowser.open(URL))
    if not app.state.ai_key and "--setup" in sys.argv:
        window.after(300, connect)
    elif app.state.ai_key:
        window.iconify()
    window.mainloop()


if __name__ == "__main__":
    main()
