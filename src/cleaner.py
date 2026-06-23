import re
import pandas as pd

def clean_song_name(name):
    if pd.isna(name):
        return ""

    name = str(name).lower()
    pattern = r'[^\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ffa-z0-9?]'
    return re.sub(pattern, '', name)