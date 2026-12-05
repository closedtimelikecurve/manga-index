# -*- coding: utf-8 -*-
"""services/role_gate.py —— 按**设备令牌的角色**挡住破坏性端点。

## 为什么只能按设备角色判，不能按"请求里带没带角色"

网页端与安卓端都在调这些端点，而它们**没有任何角色概念**：

  * `static/js/package` 里 `import.js:32`、`panel.js:36` 会 `POST /api/config` 设根目录；
  * `panel.js:378` 轮换主令牌、`:156` 恢复备份、`:364` 吊销设备；
  * `ApiLibrary.kt:209/214/239` 删作品/删社团/删页，`ApiManage.kt:122` 恢复备份。

这些调用方带的是**主令牌**或**设备令牌**，从不带"我现在是什么角色"。所以判定只能
落在凭据本身上：主令牌 = 永远开发者（它就是这台机器的钥匙），设备令牌 = 看它在
`_state/pair_devices.json` 的 `role` 字段。

## 为什么这些端点要挡

判据是「一次误触要不要人工去捡」：删作品/删社团/删页会**真删文件**；恢复备份会覆盖
`meta.db`（虽然服务端先自动快照，但库内容回退）；改 config 一处改三个实例一起变；
轮换主令牌会让所有还在用主令牌的客户端当场掉线。

## 为什么不挡上传与导入

`/api/import`、`/api/upload-chunk`、`/api/upload-commit` 是**加法**：传进来的是新作品，
错了再删一次即可。手机端"从相册导入"就靠它，挡掉等于把用户权限变成只读浏览器——
那不是"两级权限"，是"两个产品"。同理 `/api/backup/list`、`/api/backup/export`、
`/api/export/*` 只读，不挡。
"""
import logging

from services import pair_devices, roles

log = logging.getLogger(__name__)

DEV_ONLY = frozenset({
    # 真删文件（不可恢复）
    "api_delete", "api_delete_cover", "api_delete_circle", "api_delete_pages",
    "api_clear_cover", "api_set_cover", "api_artist_rename",
    "api_rename_circle", "api_dissolve_circle", "api_blacklist_post",
    # 覆盖数据库
    "api_backup_restore",
    # 一处改三个实例
    "api_config_post", "api_config_rotate_token", "api_panel_restart",
    # 决定哪台手机还能用
    "api_pair_devices", "api_pair_device_revoke",
})
"""只有开发者角色能调的端点（**按 endpoint 名，不按路径**——`request.endpoint` 就是函数名，
路由改路径时这里不用跟着改）。"""


def device_role(state_dir, device_id):
    """某台设备的角色。升级前签发的记录没有 `role` 字段，缺省按开发者算。

    缺省成 `user` 会让"升级服务端"变成"所有手机立刻失去删除权"——把权限改造
    变成功能回退。要收紧就显式降级（控制台有「全部降成用户」）。
    """
    data = pair_devices._load(state_dir)
    rec = data.get(str(device_id or ""))
    if not isinstance(rec, dict):
        return roles.ROLE_DEV
    return roles.normalize(rec.get("role") or roles.ROLE_DEV)


def blocked(endpoint, state_dir, device_id):
    """这个 endpoint 该不该被这台设备挡下 → (blocked, message)。"""
    if endpoint not in DEV_ONLY:
        return False, ""
    if device_role(state_dir, device_id) == roles.ROLE_DEV:
        return False, ""
    log.warning("权限拒绝：%s ← 设备 %s（用户角色）", endpoint, device_id)
    return True, "该操作需要开发者权限（这台设备是用户权限）"
