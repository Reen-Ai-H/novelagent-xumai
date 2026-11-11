# T4 账户与隔离

依赖：T1 合入后开工。

## 目标

从「单机单用户」变成可以放到公网给多人用：每个人只能看到自己的书。只做后端；登录/注册页面由 Claude 做，本任务提供接口和类型。

## 现状

`server/api.py` 的 `current_user()` 固定返回 `"local"`，所有接口已经通过它做归属过滤（`store` 的方法都带 `owner_id`）。这是唯一接入点。

## 要做的事

1. **数据**：`users(id, email UNIQUE, password_hash, created_at)`、`sessions(token_hash PK, user_id, expires_at, created_at)`。迁移用 `CREATE TABLE IF NOT EXISTS`；已有的 `owner_id='local'` 数据保持不动。
2. **密码**：`hashlib.scrypt`（标准库）+ 每用户随机盐；不引入 bcrypt/passlib。密码最短 8 位。
3. **接口**：
   - `POST /api/auth/register` `{email, password}` → 创建用户并登录。
   - `POST /api/auth/login` → 登录；失败统一返回「邮箱或密码不正确」，不泄露邮箱是否存在。
   - `POST /api/auth/logout`、`GET /api/auth/me`（未登录返回 401）。
   - 会话：随机 32 字节 token 放 `HttpOnly; SameSite=Lax; Path=/` cookie（生产环境加 `Secure`，由配置 `cookie_secure` 控制），库里只存 token 的 SHA-256；有效期 30 天，滑动续期。
4. **模式开关**：配置 `auth_mode: "local" | "accounts"`（默认 `local`，保持现在零配置可用）。`accounts` 模式下 `current_user()` 从 cookie 解析会话，未登录 401；`local` 模式下 auth 接口返回 404，`/api/auth/me` 返回固定本地用户。`GET /api/runtime` 增加 `auth_mode` 字段。
5. **示例书**：`accounts` 模式下，新用户首次注册时为其复制一份示例书（复用 `seed_demo(store, owner_id)`，注意现在示例书 id 是固定的，需要改成每个用户独立 id，并保持 `local` 模式行为不变）。
6. **基础防护**：登录与注册按 IP + 邮箱做内存级限流（如 10 次/10 分钟，超出返回 429）；对改写类请求（POST/PATCH/DELETE）校验 `Origin`/`Referer` 与 Host 同源。上传大小上限已有，保持。
7. **测试**（`tests/test_auth.py`）：注册/登录/登出/过期；A 用户访问 B 的作品、章节、卡片、任务全部 404（逐接口覆盖，不能漏）；限流；跨站请求被拒；`local` 模式回归；密码与 token 不出现在任何响应和日志里。

## 可改范围

`server/auth.py`（新建）、`server/api.py`、`server/store.py`、`server/config.py`、`server/main.py`、`server/demo/__init__.py`、`server/schemas.py`（新增模型与 `RuntimeInfo.auth_mode`）、`web/src/api.ts`（仅类型与方法）、`.env.example`、`tests/`。

## 验收

- `auth_mode=local` 下现有全部测试不改即通过。
- `auth_mode=accounts` 下，隔离测试覆盖 `server/api.py` 里每一个带 `book_id` 的接口。
- 交付说明里列出威胁清单：做了什么、明确没做什么（如邮箱验证、找回密码、分布式限流）。
