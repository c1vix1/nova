import dbmgr
import components
import gui 

def init():
    dbmgr.createTables()
    print("Nova server initialized.")
    try:
        print(components.components_status())
    except Exception as e:
        print("Component status error:", e)

# main.py  –  NiceGUI entry point
# --------------------------------------------------------------
  # the function we just defined

if __name__ == "__main__":
    # Initialise the DB once (the gui_main does it as well, but it’s cheap)
    import dbmgr
    dbmgr.createTables()

    # Start the NiceGUI web server
    gui.nicegui_main()