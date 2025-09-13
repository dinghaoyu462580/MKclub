import sqlite3

# 连接到数据库
conn = sqlite3.connect('orders.db')
cursor = conn.cursor()

# 尝试添加payment_id字段
try:
    cursor.execute('ALTER TABLE orders ADD COLUMN payment_id TEXT')
    print('添加payment_id字段成功')
except sqlite3.OperationalError as e:
    print(f'payment_id字段可能已存在: {e}')

# 尝试添加payment_status字段
try:
    cursor.execute('ALTER TABLE orders ADD COLUMN payment_status TEXT DEFAULT "未付款"')
    print('添加payment_status字段成功')
except sqlite3.OperationalError as e:
    print(f'payment_status字段可能已存在: {e}')

# 提交更改并关闭连接
conn.commit()
conn.close()
print('数据库更新完成')