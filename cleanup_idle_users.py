# -*- coding: utf-8 -*-
"""
清理 ains_users 中「无场且非 admin」的账号（含其 ains_user_weights 副本）。

安全措施：
    1) 执行前把待删数据导出为 SQL 备份（INSERT 语句，可直接回灌）；
    2) 先打印清单，再由 DRY_RUN 环境变量控制是否真正执行；
    3) admin 判定与 core/access.py 一致（内置 admin / is_admin / .env ADMIN_ACTOR_IDS）；
    4) 无场判定基于 ains_owner_masters.actor_id（TRIM 后比较）；
    5) 删除后复查残留，并给出统计。
"""
import sys
import os
import datetime

ROOT = "/root/causal_ai"
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import dotenv_values
from core.database import db

DRY_RUN = os.getenv("DRY_RUN", "1") != "0"
BACKUP_DIR = os.path.join(ROOT, "backup")

# ---------- 1) 生成清单 ----------
env_admin = {x.strip() for x in (dotenv_values(".env").get("ADMIN_ACTOR_IDS") or "").split(",") if x.strip()}

with db.conn.cursor() as cur:
    cur.execute("SELECT actor_id, COALESCE(is_admin, FALSE) FROM ains_users ORDER BY actor_id")
    users = cur.fetchall()
    cur.execute("SELECT DISTINCT TRIM(actor_id) FROM ains_owner_masters WHERE actor_id IS NOT NULL AND TRIM(actor_id) <> ''")
    owners = {r[0] for r in cur.fetchall()}

keep_admin = [a for a, adm in users if a == "admin" or adm or a in env_admin]
keep_owner = [a for a, _ in users if a in owners]
targets = [a for a, adm in users if a != "admin" and not adm and a not in env_admin and a not in owners]

print("== 账号总数 %d ==" % len(users))
print("== 保留 admin: %s ==" % keep_admin)
print("== 保留场主: %s ==" % keep_owner)
print("== 待清理: %d 个 ==" % len(targets))
for t in targets:
    print("    -", t)

if not targets:
    print("没有需要清理的账号。")
    raise SystemExit(0)

# ---------- 2) 备份 ----------
os.makedirs(BACKUP_DIR, exist_ok=True)
stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
backup_path = os.path.join(BACKUP_DIR, "cleanup_idle_users_%s.sql" % stamp)


def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, datetime.datetime):
        return "'%s'" % v.isoformat()
    return "'" + str(v).replace("'", "''") + "'"


with db.conn.cursor() as cur:
    cur.execute("SELECT * FROM ains_users WHERE actor_id = ANY(%s)", (targets,))
    cols = [c.name for c in cur.description]
    user_rows = cur.fetchall()
    cur.execute("SELECT * FROM ains_user_weights WHERE actor_id = ANY(%s)", (targets,))
    wcols = [c.name for c in cur.description]
    weight_rows = cur.fetchall()

with open(backup_path, "w", encoding="utf-8") as f:
    f.write("-- 清理无场非 admin 账号的备份 %s\n" % stamp)
    f.write("-- ains_users: %d 行, ains_user_weights: %d 行\n" % (len(user_rows), len(weight_rows)))
    f.write("BEGIN;\n")
    for row in user_rows:
        vals = ", ".join(lit(v) for v in row)
        f.write("INSERT INTO ains_users (%s) VALUES (%s);\n" % (", ".join(cols), vals))
    for row in weight_rows:
        vals = ", ".join(lit(v) for v in row)
        f.write("INSERT INTO ains_user_weights (%s) VALUES (%s);\n" % (", ".join(wcols), vals))
    f.write("COMMIT;\n")

print("== 已备份到 %s（users=%d, weights=%d）==" % (backup_path, len(user_rows), len(weight_rows)))

if DRY_RUN:
    print("== DRY_RUN=1，仅备份未删除。设置 DRY_RUN=0 执行删除 ==")
    raise SystemExit(0)

# ---------- 3) 执行删除 ----------
deleted_users, deleted_weights, failed = 0, 0, []
for a in targets:
    try:
        with db.conn.cursor() as cur:
            cur.execute("DELETE FROM ains_user_weights WHERE actor_id = %s", (a,))
            deleted_weights += cur.rowcount
            cur.execute("DELETE FROM ains_users WHERE actor_id = %s OR TRIM(actor_id) = %s", (a, a))
            deleted_users += cur.rowcount
    except Exception as e:
        failed.append((a, str(e)))
        print("[失败] %s -> %s" % (a, e))

# ---------- 4) 复查 ----------
remaining = [a for a in targets if db.get_user(a) is not None]
with db.conn.cursor() as cur:
    cur.execute("SELECT COUNT(*) FROM ains_user_weights WHERE actor_id = ANY(%s)", (targets,))
    left_weights = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM ains_users")
    total_left = cur.fetchone()[0]

print("\n== 结果 ==")
print("删除 ains_users 行: %d" % deleted_users)
print("删除 ains_user_weights 行: %d" % deleted_weights)
print("失败: %s" % (failed or "无"))
print("账号残留: %s" % (remaining or "无"))
print("权重残留: %d" % left_weights)
print("当前账号总数: %d" % total_left)
