import shutil
import os
from datetime import datetime

def backup(master_path, history_dir):
    if not os.path.exists(master_path):
        return

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = os.path.join(history_dir, f"master_{ts}.xlsx")

    shutil.copy(master_path, dst)