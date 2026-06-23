import pandas as pd
import os
from datetime import datetime

def log_added(added, log_dir):
    if not added:
        return

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    df = pd.DataFrame(list(added), columns=['曲名','BV号'])
    df['时间'] = ts

    path = os.path.join(log_dir, f"log_{ts}.xlsx")
    df.to_excel(path, index=False)