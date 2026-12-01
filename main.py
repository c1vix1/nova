import threading

import dbmgr
import components
from gui import app


def init():
    dbmgr.createTables()
    print("Nova server initialized.")
    print(components.components_status())


if __name__ == "__main__":
    init()
    port = 5000
    print(f"Starting Nova GUI on http://0.0.0.0:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
