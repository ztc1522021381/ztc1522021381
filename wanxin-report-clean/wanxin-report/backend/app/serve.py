"""服务器方式启动：按环境变量决定监听地址、端口和 HTTPS，条件不满足时拒绝启动并说明原因。

用法（在 backend 目录下）：python -m app.serve
  WX_HOST            监听地址，默认 127.0.0.1；对内网开放填 0.0.0.0 或本机内网地址
  WX_PORT            端口，默认 8000
  WX_ALLOWED_HOSTS   同事访问时用的地址或域名，逗号分隔
  WX_TLS_CERT / WX_TLS_KEY   HTTPS 证书与私钥（PEM），由企业内部签发
  WX_AUTH_MODE       demo / account / sso；对本机以外开放时不能是 demo

加 --check 只检查配置、不启动（Windows 的 start_server.bat 先做这一步，再用 uvicorn 命令行启动）。
"""
import os
import sys

from . import settings


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    host = settings.bind_host()
    problems = settings.exposure_problems(host)
    port = (os.environ.get("WX_PORT") or "").strip()
    if port and port != str(settings.PORT):
        problems.append(f"WX_PORT={port} 不可用，端口必须是 1024 到 65535 之间的数字。")
    if problems:
        print("[错误] 不能按当前配置启动：")
        for p in problems:
            print("  - " + p)
        return 2
    tls = settings.tls_files()
    if "--check" in argv:
        print(f"[检查通过] 将监听 {'https' if tls else 'http'}://{host}:{settings.PORT}，登录方式 {settings.auth_mode()}。")
        return 0
    import uvicorn

    settings.served_host = host
    print(f"[启动] 监听 {'https' if tls else 'http'}://{host}:{settings.PORT}，登录方式 {settings.auth_mode()}。")
    kwargs = {"ssl_certfile": tls[0], "ssl_keyfile": tls[1]} if tls else {}
    uvicorn.run("app.main:app", host=host, port=settings.PORT, **kwargs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
