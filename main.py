import dbmgr
import components

def init():
    dbmgr.createTables()
    print("Nova server initialized.")
    try:
        print(components.components_status())
    except Exception as e:
        print("Component status error:", e)

if __name__ == "__main__":
    init()
    from gui import NovaApp
    print("Starting Nova native GUI...")
    NovaApp().mainloop()
