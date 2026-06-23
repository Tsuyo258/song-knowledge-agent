import os
import pandas as pd

def load_master(path):
    if not os.path.exists(path):
        return pd.DataFrame(columns=['曲名','BV号','时间段'])
    return pd.read_excel(path)

def merge(df_master, df_new):
    before = set(zip(df_master['曲名'], df_master['BV号']))

    df_all = pd.concat([df_master, df_new], ignore_index=True)

    df_all = df_all.drop_duplicates(
        subset=['曲名','BV号'],
        keep='first'
    )

    after = set(zip(df_all['曲名'], df_all['BV号'])

)
    added = after - before

    return df_all, added