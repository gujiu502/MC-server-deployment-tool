"""Local deployment and process helpers."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import NamedTemporaryFile
import zipfile

import requests

EULA = "https://www.minecraft.net/en-us/eula"
MANIFEST = "https://launchermeta.mojang.com/mc/game/version_manifest.json"
FORGE_REPO = "https://api.github.com/repos/gujiu502/minecraft_Forge_Servers_installer/contents/"
FABRIC_META = "https://meta.fabricmc.net/v2/versions"
OFFLINE_VERSIONS = ("1.21.4", "1.21.1", "1.20.6", "1.20.4", "1.20.1", "1.19.4",
                    "1.18.2", "1.17.1", "1.16.5")


def save_json(path, data):
    part = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            part = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
        part.replace(path)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)


def java_executable():
    java_home = os.environ.get("JAVA_HOME")
    java_name = "java.exe" if os.name == "nt" else "java"
    if java_home:
        candidate = Path(java_home) / "bin" / java_name
        if candidate.is_file():
            return str(candidate)
    executable = shutil.which(java_name)
    if executable:
        return executable
    for version in ("21", "17", "11"):
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Java" / f"jdk-{version}" / "bin" / java_name
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("未找到 Java。请安装与目标版本相容的 Java，或设置 JAVA_HOME。")


def existing_dir(text):
    if not text.strip():
        raise ValueError("请选择一个目录。")
    path = Path(text.strip()).expanduser()
    if not path.is_dir():
        raise ValueError("请选择一个已存在的目录。")
    return path.resolve()


def get_versions():
    response = requests.get(MANIFEST, timeout=(5, 12))
    response.raise_for_status()
    return [entry["id"] for entry in response.json()["versions"] if entry["type"] == "release"]


def download_url(game_version, flavor):
    if flavor == "forge":
        response = requests.get(FORGE_REPO, timeout=(5, 12))
        response.raise_for_status()
        prefix = f"forge-{game_version}-"
        names = sorted(entry["name"] for entry in response.json()
                       if entry.get("type") == "file" and entry["name"].startswith(prefix)
                       and entry["name"].endswith("-installer.jar") and "/" not in entry["name"])
        if not names:
            raise ValueError(f"没有找到支持 Minecraft {game_version} 的 Forge 安装程序。")
        return f"https://raw.githubusercontent.com/gujiu502/minecraft_Forge_Servers_installer/main/{names[-1]}"
    loader_response = requests.get(f"{FABRIC_META}/loader/{game_version}", timeout=(5, 12))
    loader_response.raise_for_status()
    installer_response = requests.get(f"{FABRIC_META}/installer", timeout=(5, 12))
    installer_response.raise_for_status()
    loader = next((item["loader"]["version"] for item in loader_response.json() if item["loader"]["stable"]), None)
    installer = next((item["version"] for item in installer_response.json() if item["stable"]), None)
    if not loader or not installer:
        raise ValueError(f"没有找到支持 Minecraft {game_version} 的稳定 Fabric 启动器。")
    return f"{FABRIC_META}/loader/{game_version}/{loader}/{installer}/server/jar"


def deploy(game_version, flavor, path, update, message, eula_accepted):
    if not eula_accepted:
        raise ValueError("请先阅读并确认 Minecraft EULA。")
    if any(path.iterdir()):
        raise FileExistsError("请选择一个空目录。部署会创建新服务端文件。")
    url = download_url(game_version, flavor)
    target = path / ("forge-installer.jar" if flavor == "forge" else "fabric-server-launch.jar")
    message("正在下载服务端文件…")
    part = None
    try:
        with requests.get(url, stream=True, timeout=(5, 30)) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length", "0"))
            with NamedTemporaryFile("wb", dir=path, suffix=".part", delete=False) as handle:
                part = Path(handle.name)
                written = 0
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    handle.write(chunk)
                    written += len(chunk)
                    if total:
                        update(min(96, 96 * written // total))
        if not zipfile.is_zipfile(part):
            raise ValueError("下载所得不是有效的 JAR 文件。")
        # The hard link publishes the complete file without replacing an existing JAR.
        os.link(part, target)
    finally:
        if part is not None:
            part.unlink(missing_ok=True)
    if flavor == "forge":
        message("正在安装 Forge…")
        subprocess.run([java_executable(), "-jar", str(target), "--installServer"],
                       cwd=path, capture_output=True, text=True, errors="replace", timeout=900, check=True)
    with (path / "eula.txt").open("x", encoding="utf-8") as handle:
        handle.write("eula=true\n")
    update(100)


def launch_command(path, memory, flavor):
    java = java_executable()
    memory_arg = f"-Xmx{memory}M"
    if flavor == "forge":
        name = "win_args.txt" if os.name == "nt" else "unix_args.txt"
        args = sorted(path.glob(f"libraries/net/minecraftforge/forge/*/{name}"))
        if len(args) > 1:
            raise ValueError("目录包含多个 Forge 版本，请选择仅含一个版本的目录。")
        if args:
            return [java, memory_arg, "@" + str(args[0].relative_to(path)), "nogui"]
        jars = sorted(p for p in path.glob("forge-*.jar") if "installer" not in p.name)
        if len(jars) > 1:
            raise ValueError("目录包含多个 Forge JAR，请选择仅含一个版本的目录。")
        candidates = [*jars, path / "server.jar"]
    else:
        candidates = [path / "fabric-server-launch.jar", path / "fabric-installer.jar"]
    jar = next((candidate for candidate in candidates if candidate.is_file()), None)
    if jar is None:
        raise FileNotFoundError("找不到服务端启动文件。请检查目录和服务器类型。")
    return [java, memory_arg, "-jar", jar.name, "nogui"]


def inspect_optifine(path):
    mods = path / "mods"
    return sorted(p for p in mods.glob("*.jar") if p.is_file() and "optifine" in p.name.lower())


def quarantine(path, matches):
    target_folder = path / "incompatible_mods"
    target_folder.mkdir(exist_ok=True)
    moved, conflicts = [], []
    for original in matches:
        target = target_folder / original.name
        try:
            os.link(original, target)
        except FileExistsError:
            conflicts.append(original.name)
            continue
        try:
            original.unlink()
        except OSError:
            target.unlink()
            raise
        moved.append(original.name)
    return moved, conflicts
