import pandas as pd

df = pd.read_parquet('/home/lenovo/bazaar-pipeline/.hidden/order_book_sample.parquet')
df_day = pd.concat([df] * 1440, ignore_index=True)
mem = df_day.memory_usage(deep=True).sum()
print("Memory usage of one day:", mem, "bytes")
print("In MB:", mem / (1024**2), "MB")
print("In GB:", mem / (1024**3), "GB")
