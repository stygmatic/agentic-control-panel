"""Keeps this PC from sleeping while the window is open. Close the window to let it sleep again."""
import ctypes, tkinter as tk

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
set_state = ctypes.windll.kernel32.SetThreadExecutionState

root = tk.Tk()
root.title("Keep awake")
root.geometry("260x140")
root.resizable(False, False)
screen = tk.BooleanVar(value=False)


def apply():
    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | (ES_DISPLAY_REQUIRED if screen.get() else 0)
    set_state(flags)


def refresh():
    apply()               # re-assert every 30 s so nothing quietly undoes it
    root.after(30000, refresh)


tk.Label(root, text="PC will not sleep", font=("Segoe UI", 13, "bold")).pack(pady=(16, 4))
tk.Label(root, text="Close this window to allow sleep.", fg="#666").pack()
tk.Checkbutton(root, text="Keep the screen on too", variable=screen, command=apply).pack(pady=10)


def done():
    set_state(ES_CONTINUOUS)   # back to normal
    root.destroy()


root.protocol("WM_DELETE_WINDOW", done)
refresh()
root.mainloop()
