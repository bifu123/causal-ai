"""Socket.IO 观测者组合隔离：所有实时消息必须定位到 owner_id + actor_id。"""


def observer_room(owner_id, actor_id):
    """返回组合房间；缺少任一身份维度时拒绝生成房间。"""
    owner = str(owner_id or "").strip()
    actor = str(actor_id or "").strip()
    if not owner or not actor:
        return None
    return f"observer:{owner}:{actor}"


def with_socket_route(payload, owner_id, actor_id):
    """附加路由身份；与节点自身 owner_id（可能是异场节点）分开。"""
    data = dict(payload or {})
    data["socket_owner_id"] = str(owner_id or "").strip()
    data["socket_actor_id"] = str(actor_id or "").strip()
    return data
