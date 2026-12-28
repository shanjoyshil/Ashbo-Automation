import sqlite3, json
con = sqlite3.connect('data/portal_state.db')
print(con.execute("select name, sql from sqlite_master where type='table'").fetchall())
