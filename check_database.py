import sqlite3

databases = ["user.db", "questions.db"]

for db_name in databases:
    print("\n正在统计数据库：", db_name)

    conn = sqlite3.connect(db_name)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT name FROM sqlite_master
        WHERE type='table'
        AND name != 'sqlite_sequence'
    """)

    tables = cursor.fetchall()

    for table in tables:
        table_name = table[0]

        cursor.execute(f'SELECT COUNT(*) FROM "{table_name}"')
        count = cursor.fetchone()[0]

        print(f"{table_name}：{count} 条记录")

    conn.close()

print("\n全部统计完成！")