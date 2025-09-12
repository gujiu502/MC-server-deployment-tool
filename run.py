import sys
import os
import subprocess
import json
import datetime
import threading
import requests
from PyQt6.QtWidgets import (QApplication, QMainWindow, QTabWidget, QWidget, 
                            QVBoxLayout, QHBoxLayout, QLabel, QPushButton, 
                            QLineEdit, QComboBox, QTextEdit, QProgressBar,
                            QFileDialog, QMessageBox, QFrame, QGridLayout,
                            QGroupBox, QSpacerItem, QSizePolicy)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QIcon, QPalette, QColor

CONFIG_FILE = "config.json"
CACHE_FILE = "cache.json"

class DownloadThread(QThread):
    progress_updated = pyqtSignal(int)
    log_message = pyqtSignal(str)
    finished = pyqtSignal(bool, str)
    
    def __init__(self, mc_version, server_type, install_path, parent=None):
        super().__init__(parent)
        self.mc_version = mc_version
        self.server_type = server_type
        self.install_path = install_path
        
    def run(self):
        try:
            if self.server_type == "forge":
                # 获取Forge版本逻辑
                response = requests.get("https://api.github.com/repos/gujiu502/minecraft_Forge_Servers_installer/contents/", timeout=10)
                response.raise_for_status()
                files = response.json()
                forge_versions = [file['name'] for file in files if file['name'].startswith('forge-') and file['name'].endswith('-installer.jar')]
                
                forge_version = None
                for version in forge_versions:
                    if self.mc_version in version:
                        forge_version = version
                        break
                
                if not forge_version:
                    self.finished.emit(False, "未找到匹配的 Forge 版本")
                    return
                
                url = f"https://raw.githubusercontent.com/gujiu502/minecraft_Forge_Servers_installer/main/{forge_version}"
                
            elif self.server_type == "fabric":
                fabric_loader_version = "0.16.10"
                fabric_installer_version = "1.0.1"
                url = f"https://meta.fabricmc.net/v2/versions/loader/{self.mc_version}/{fabric_loader_version}/{fabric_installer_version}/server/jar"
            
            self.log_message.emit(f"正在下载 {self.server_type} 服务器文件...")
            file_path = os.path.join(self.install_path, f"{self.server_type}-installer.jar")
            
            response = requests.get(url, stream=True, timeout=30)
            response.raise_for_status()
            total_size = int(response.headers.get('content-length', 0))
            downloaded_size = 0
            
            with open(file_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded_size += len(chunk)
                        if total_size > 0:
                            progress = int((downloaded_size / total_size) * 100)
                            self.progress_updated.emit(progress)
            
            self.log_message.emit(f"{self.server_type} 安装程序下载完成")
            self.finished.emit(True, file_path)
            
        except Exception as e:
            self.finished.emit(False, str(e))

class ServerThread(QThread):
    log_message = pyqtSignal(str)
    server_stopped = pyqtSignal()
    
    def __init__(self, server_path, memory, server_type, parent=None):
        super().__init__(parent)
        self.server_path = server_path
        self.memory = memory
        self.server_type = server_type
        self.process = None
        
    def run(self):
        try:
            # 查找Java路径
            java_paths = [
                r"C:\Program Files\Java\jdk-11\bin\java.exe",
                r"C:\Program Files\Java\jdk-17\bin\java.exe", 
                r"C:\Program Files\Java\jdk-21\bin\java.exe",
                "java"
            ]
            
            java_path = None
            for path in java_paths:
                try:
                    if path == "java":
                        subprocess.run([path, "-version"], capture_output=True, check=True)
                        java_path = path
                        break
                    elif os.path.exists(path):
                        java_path = path
                        break
                except:
                    continue
            
            if not java_path:
                self.log_message.emit("❌ 未找到Java，请确保已安装Java")
                return
            
            # 查找服务器jar文件
            server_jar = None
            if self.server_type == "fabric":
                server_jar = "fabric-server-launch.jar"
                if not os.path.exists(os.path.join(self.server_path, server_jar)):
                    server_jar = "fabric-installer.jar"
            elif self.server_type == "forge":
                for file in os.listdir(self.server_path):
                    if file.startswith("forge-") and file.endswith(".jar") and "installer" not in file:
                        server_jar = file
                        break
                if not server_jar:
                    server_jar = "server.jar"
            
            server_jar_path = os.path.join(self.server_path, server_jar)
            if not os.path.exists(server_jar_path):
                self.log_message.emit(f"❌ 未找到服务器文件: {server_jar}")
                return
            
            self.log_message.emit(f"🚀 启动 {self.server_type} 服务器: {server_jar}")
            
            cmd = [java_path, f"-Xmx{self.memory}M", "-jar", server_jar, "nogui"]
            
            self.process = subprocess.Popen(
                cmd,
                cwd=self.server_path,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                universal_newlines=True
            )
            
            for line in iter(self.process.stdout.readline, ''):
                if line:
                    self.log_message.emit(line.strip())
            
            self.process.wait()
            
        except Exception as e:
            self.log_message.emit(f"❌ 服务器启动失败: {e}")
        finally:
            self.server_stopped.emit()
    
    def stop_server(self):
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()

class ModernMinecraftGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.server_thread = None
        self.download_thread = None
        self.init_ui()
        self.load_config()
        
    def init_ui(self):
        self.setWindowTitle("🎮 Minecraft 服务器管理器 - PyQt6版")
        self.setGeometry(100, 100, 900, 700)
        
        # 设置样式
        self.setStyleSheet("""
            QMainWindow {
                background-color: #2b2b2b;
                color: #ffffff;
            }
            QTabWidget::pane {
                border: 1px solid #555555;
                background-color: #3c3c3c;
            }
            QTabBar::tab {
                background-color: #555555;
                color: #ffffff;
                padding: 10px 20px;
                margin-right: 2px;
                border-top-left-radius: 5px;
                border-top-right-radius: 5px;
            }
            QTabBar::tab:selected {
                background-color: #0078d4;
            }
            QPushButton {
                background-color: #0078d4;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 5px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #106ebe;
            }
            QPushButton:pressed {
                background-color: #005a9e;
            }
            QPushButton:disabled {
                background-color: #555555;
                color: #888888;
            }
            QLineEdit, QComboBox {
                background-color: #555555;
                color: #ffffff;
                border: 1px solid #777777;
                padding: 8px;
                border-radius: 3px;
            }
            QTextEdit {
                background-color: #1e1e1e;
                color: #ffffff;
                border: 1px solid #555555;
                border-radius: 5px;
            }
            QLabel {
                color: #ffffff;
            }
            QGroupBox {
                color: #ffffff;
                border: 2px solid #555555;
                border-radius: 5px;
                margin-top: 10px;
                padding-top: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px 0 5px;
            }
            QProgressBar {
                border: 1px solid #555555;
                border-radius: 5px;
                text-align: center;
            }
            QProgressBar::chunk {
                background-color: #0078d4;
                border-radius: 3px;
            }
        """)
        
        # 创建中央部件和标签页
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        
        layout = QVBoxLayout(central_widget)
        
        # 标题
        title_label = QLabel("🎮 Minecraft 服务器管理器")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setFont(QFont("Arial", 20, QFont.Weight.Bold))
        layout.addWidget(title_label)
        
        # 创建标签页
        self.tab_widget = QTabWidget()
        layout.addWidget(self.tab_widget)
        
        # 创建各个标签页
        self.create_deploy_tab()
        self.create_launcher_tab()
        self.create_file_manager_tab()
        
    def create_deploy_tab(self):
        """创建部署标签页"""
        deploy_widget = QWidget()
        layout = QVBoxLayout(deploy_widget)
        
        # 服务器配置组
        config_group = QGroupBox("⚙️ 服务器配置")
        config_layout = QGridLayout(config_group)
        
        # 服务器类型
        config_layout.addWidget(QLabel("服务器类型:"), 0, 0)
        self.server_type_combo = QComboBox()
        self.server_type_combo.addItems(["forge", "fabric"])
        config_layout.addWidget(self.server_type_combo, 0, 1)
        
        # Minecraft版本
        config_layout.addWidget(QLabel("Minecraft 版本:"), 1, 0)
        self.version_combo = QComboBox()
        self.version_combo.addItems(self.get_minecraft_versions())
        self.version_combo.setCurrentText("1.16.5")
        config_layout.addWidget(self.version_combo, 1, 1)
        
        # 安装路径
        config_layout.addWidget(QLabel("安装路径:"), 2, 0)
        path_layout = QHBoxLayout()
        self.install_path_edit = QLineEdit(os.getcwd())
        path_layout.addWidget(self.install_path_edit)
        browse_btn = QPushButton("📁 浏览")
        browse_btn.clicked.connect(self.browse_install_path)
        path_layout.addWidget(browse_btn)
        config_layout.addLayout(path_layout, 2, 1)
        
        layout.addWidget(config_group)
        
        # 部署按钮
        self.deploy_btn = QPushButton("🚀 开始部署服务器")
        self.deploy_btn.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        self.deploy_btn.clicked.connect(self.deploy_server)
        layout.addWidget(self.deploy_btn)
        
        # 进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)
        
        # 部署日志
        log_group = QGroupBox("📋 部署日志")
        log_layout = QVBoxLayout(log_group)
        self.deploy_log = QTextEdit()
        self.deploy_log.setMaximumHeight(200)
        log_layout.addWidget(self.deploy_log)
        layout.addWidget(log_group)
        
        self.tab_widget.addTab(deploy_widget, "🚀 服务器部署")
        
    def create_launcher_tab(self):
        """创建启动器标签页"""
        launcher_widget = QWidget()
        layout = QVBoxLayout(launcher_widget)
        
        # 服务器设置组
        settings_group = QGroupBox("🎮 服务器设置")
        settings_layout = QGridLayout(settings_group)
        
        # 服务器路径
        settings_layout.addWidget(QLabel("服务器路径:"), 0, 0)
        path_layout = QHBoxLayout()
        self.launcher_path_edit = QLineEdit(os.getcwd())
        path_layout.addWidget(self.launcher_path_edit)
        browse_launcher_btn = QPushButton("📁 浏览")
        browse_launcher_btn.clicked.connect(self.browse_launcher_path)
        path_layout.addWidget(browse_launcher_btn)
        settings_layout.addLayout(path_layout, 0, 1)
        
        # 内存设置
        settings_layout.addWidget(QLabel("内存 (MB):"), 1, 0)
        self.memory_edit = QLineEdit("1024")
        settings_layout.addWidget(self.memory_edit, 1, 1)
        
        # 端口设置
        settings_layout.addWidget(QLabel("端口:"), 2, 0)
        self.port_edit = QLineEdit("25565")
        settings_layout.addWidget(self.port_edit, 2, 1)
        
        layout.addWidget(settings_group)
        
        # 控制按钮
        control_layout = QHBoxLayout()
        self.start_btn = QPushButton("▶️ 启动服务器")
        self.start_btn.setStyleSheet("QPushButton { background-color: #28a745; } QPushButton:hover { background-color: #218838; }")
        self.start_btn.clicked.connect(self.start_server)
        control_layout.addWidget(self.start_btn)
        
        self.stop_btn = QPushButton("⏹️ 停止服务器")
        self.stop_btn.setStyleSheet("QPushButton { background-color: #dc3545; } QPushButton:hover { background-color: #c82333; }")
        self.stop_btn.clicked.connect(self.stop_server)
        self.stop_btn.setEnabled(False)
        control_layout.addWidget(self.stop_btn)
        
        layout.addLayout(control_layout)
        
        # 服务器状态
        self.status_label = QLabel("🔴 服务器未运行")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        layout.addWidget(self.status_label)
        
        # 服务器日志
        log_group = QGroupBox("📊 服务器日志")
        log_layout = QVBoxLayout(log_group)
        self.launcher_log = QTextEdit()
        log_layout.addWidget(self.launcher_log)
        layout.addWidget(log_group)
        
        self.tab_widget.addTab(launcher_widget, "🎮 服务器启动")
        
    def create_file_manager_tab(self):
        """创建文件管理标签页"""
        file_widget = QWidget()
        layout = QVBoxLayout(file_widget)
        
        # 标题
        title_label = QLabel("📁 快速文件管理")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_label.setFont(QFont("Arial", 16, QFont.Weight.Bold))
        layout.addWidget(title_label)
        
        # 文件夹按钮网格
        buttons_layout = QGridLayout()
        
        # 模组文件夹
        mods_btn = QPushButton("🧩 模组文件夹\n管理游戏模组")
        mods_btn.setMinimumHeight(80)
        mods_btn.clicked.connect(lambda: self.open_folder("mods"))
        buttons_layout.addWidget(mods_btn, 0, 0)
        
        # 地图文件夹
        world_btn = QPushButton("🌍 地图文件夹\n管理游戏世界")
        world_btn.setMinimumHeight(80)
        world_btn.clicked.connect(lambda: self.open_folder("world"))
        buttons_layout.addWidget(world_btn, 0, 1)
        
        # 服务器文件夹
        server_btn = QPushButton("🖥️ 服务器文件夹\n服务器核心文件")
        server_btn.setMinimumHeight(80)
        server_btn.clicked.connect(lambda: self.open_folder("server"))
        buttons_layout.addWidget(server_btn, 1, 0)
        
        # 配置文件夹
        config_btn = QPushButton("⚙️ 配置文件夹\n服务器配置文件")
        config_btn.setMinimumHeight(80)
        config_btn.clicked.connect(lambda: self.open_folder("config"))
        buttons_layout.addWidget(config_btn, 1, 1)
        
        layout.addLayout(buttons_layout)
        
        # 模组管理
        mod_group = QGroupBox("🔧 模组管理")
        mod_layout = QVBoxLayout(mod_group)
        
        incompatible_btn = QPushButton("🚫 检查不兼容模组")
        incompatible_btn.setStyleSheet("QPushButton { background-color: #fd7e14; } QPushButton:hover { background-color: #e8690b; }")
        incompatible_btn.clicked.connect(self.check_incompatible_mods)
        mod_layout.addWidget(incompatible_btn)
        
        layout.addWidget(mod_group)
        
        # 添加弹性空间
        layout.addStretch()
        
        self.tab_widget.addTab(file_widget, "📁 文件管理")
    
    def get_minecraft_versions(self):
        """获取Minecraft版本列表"""
        try:
            if os.path.exists(CACHE_FILE):
                with open(CACHE_FILE, "r", encoding='utf-8') as f:
                    cache = json.load(f)
                    if "minecraft_versions" in cache:
                        return cache["minecraft_versions"]
            
            response = requests.get("https://launchermeta.mojang.com/mc/game/version_manifest.json", timeout=10)
            response.raise_for_status()
            versions = response.json().get("versions", [])
            mc_versions = [version["id"] for version in versions if version["type"] == "release"]
            
            # 保存到缓存
            cache = {"minecraft_versions": mc_versions}
            with open(CACHE_FILE, "w", encoding='utf-8') as f:
                json.dump(cache, f, ensure_ascii=False, indent=2)
            
            return mc_versions
        except:
            return ["1.21.4", "1.21.3", "1.21.2", "1.21.1", "1.21", "1.20.6", "1.20.5", "1.20.4", "1.20.3", "1.20.2", "1.20.1", "1.20", "1.19.4", "1.19.3", "1.19.2", "1.19.1", "1.19", "1.18.2", "1.18.1", "1.18", "1.17.1", "1.17", "1.16.5"]
    
    def load_config(self):
        """加载配置"""
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding='utf-8') as f:
                    config = json.load(f)
                    self.install_path_edit.setText(config.get("install_path", os.getcwd()))
                    self.launcher_path_edit.setText(config.get("launcher_path", os.getcwd()))
            except Exception as e:
                self.log_message(f"加载配置失败: {e}")
    
    def save_config(self):
        """保存配置"""
        config = {
            "install_path": self.install_path_edit.text(),
            "launcher_path": self.launcher_path_edit.text()
        }
        try:
            with open(CONFIG_FILE, "w", encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.log_message(f"保存配置失败: {e}")
    
    def log_message(self, message, is_launcher=False):
        """记录日志消息"""
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        formatted_message = f"[{timestamp}] {message}"
        
        if is_launcher:
            self.launcher_log.append(formatted_message)
        else:
            self.deploy_log.append(formatted_message)
        
        print(formatted_message)
    
    def browse_install_path(self):
        """浏览安装路径"""
        path = QFileDialog.getExistingDirectory(self, "选择安装路径")
        if path:
            self.install_path_edit.setText(path)
    
    def browse_launcher_path(self):
        """浏览启动器路径"""
        path = QFileDialog.getExistingDirectory(self, "选择服务器路径")
        if path:
            self.launcher_path_edit.setText(path)
    
    def open_folder(self, folder_type):
        """打开文件夹"""
        try:
            base_path = self.launcher_path_edit.text()
            
            folder_mapping = {
                "mods": "mods",
                "world": "world", 
                "server": self.install_path_edit.text(),
                "config": "config"
            }
            
            if folder_type == "server":
                folder_path = folder_mapping[folder_type]
            else:
                folder_path = os.path.join(base_path, folder_mapping[folder_type])
            
            if not os.path.exists(folder_path) and folder_type != "server":
                os.makedirs(folder_path)
                self.log_message(f"创建文件夹: {folder_path}")
            
            os.startfile(folder_path)
            self.log_message(f"打开文件夹: {folder_path}")
            
        except Exception as e:
            self.log_message(f"打开文件夹失败: {e}")
            QMessageBox.critical(self, "错误", f"打开文件夹失败: {e}")
    
    def check_incompatible_mods(self):
        """检查不兼容模组"""
        try:
            server_path = self.launcher_path_edit.text()
            self.move_incompatible_mods(server_path)
            QMessageBox.information(self, "完成", "不兼容模组检查完成！")
        except Exception as e:
            QMessageBox.critical(self, "错误", f"检查失败: {e}")
    
    def move_incompatible_mods(self, server_path):
        """移动不兼容的模组"""
        try:
            mods_folder = os.path.join(server_path, "mods")
            incompatible_folder = os.path.join(server_path, "incompatible_mods")
            
            if not os.path.exists(mods_folder):
                return
            
            if not os.path.exists(incompatible_folder):
                os.makedirs(incompatible_folder)
            
            # 已知不兼容的模组列表
            incompatible_mods = ["OptiFine", "optifine", "Optifine"]
            moved_count = 0
            
            for mod_file in os.listdir(mods_folder):
                if not mod_file.endswith(".jar"):
                    continue
                    
                if any(incompatible in mod_file for incompatible in incompatible_mods):
                    src_path = os.path.join(mods_folder, mod_file)
                    dst_path = os.path.join(incompatible_folder, mod_file)
                    
                    if os.path.exists(dst_path):
                        os.remove(dst_path)
                    
                    os.rename(src_path, dst_path)
                    self.log_message(f"已移动不兼容的模组: {mod_file}")
                    moved_count += 1
            
            if moved_count == 0:
                self.log_message("未发现不兼容模组")
                    
        except Exception as e:
            self.log_message(f"移动不兼容模组失败: {e}")
    
    def deploy_server(self):
        """部署服务器"""
        if self.download_thread and self.download_thread.isRunning():
            return
        
        mc_version = self.version_combo.currentText()
        server_type = self.server_type_combo.currentText()
        install_path = self.install_path_edit.text()
        
        if not os.path.isdir(install_path):
            QMessageBox.critical(self, "错误", "安装路径无效")
            return
        
        self.deploy_btn.setEnabled(False)
        self.deploy_btn.setText("⏳ 部署中...")
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        
        self.log_message("🚀 开始部署服务器...")
        
        # 创建下载线程
        self.download_thread = DownloadThread(mc_version, server_type, install_path)
        self.download_thread.progress_updated.connect(self.progress_bar.setValue)
        self.download_thread.log_message.connect(self.log_message)
        self.download_thread.finished.connect(self.on_download_finished)
        self.download_thread.start()
    
    def on_download_finished(self, success, result):
        """下载完成处理"""
        if success:
            self.log_message("✅ 下载完成，开始安装...")
            self.setup_server(result)
        else:
            self.log_message(f"❌ 下载失败: {result}")
        
        self.deploy_btn.setEnabled(True)
        self.deploy_btn.setText("🚀 开始部署服务器")
        self.progress_bar.setVisible(False)
    
    def setup_server(self, installer_path):
        """安装服务器"""
        try:
            server_type = self.server_type_combo.currentText()
            mc_version = self.version_combo.currentText()
            install_path = os.path.dirname(installer_path)
            
            self.log_message(f"正在安装 {server_type} 服务器...")
            
            # 查找Java路径
            java_paths = [
                r"C:\Program Files\Java\jdk-11\bin\java.exe",
                r"C:\Program Files\Java\jdk-17\bin\java.exe",
                r"C:\Program Files\Java\jdk-21\bin\java.exe",
                "java"
            ]
            
            java_path = None
            for path in java_paths:
                try:
                    if path == "java":
                        subprocess.run([path, "-version"], capture_output=True, check=True)
                        java_path = path
                        break
                    elif os.path.exists(path):
                        java_path = path
                        break
                except:
                    continue
            
            if not java_path:
                self.log_message("❌ 未找到Java，请确保已安装Java")
                return
            
            if server_type == "forge":
                cmd = [java_path, "-jar", installer_path, "--installServer"]
            elif server_type == "fabric":
                cmd = [java_path, "-jar", installer_path, "server", mc_version]
            
            result = subprocess.run(cmd, cwd=install_path, capture_output=True, text=True)
            
            if result.returncode == 0:
                self.log_message(f"✅ {server_type} 安装完成")
                
                # 生成eula.txt文件
                eula_file_path = os.path.join(install_path, "eula.txt")
                with open(eula_file_path, "w") as eula_file:
                    eula_file.write("eula=true\n")
                self.log_message("✅ 已生成 eula.txt 文件并同意 EULA")
                self.log_message("🎉 部署完成！")
            else:
                self.log_message(f"❌ 安装失败: {result.stderr}")
                
        except Exception as e:
            self.log_message(f"❌ 安装失败: {e}")
    
    def start_server(self):
        """启动服务器"""
        if self.server_thread and self.server_thread.isRunning():
            return
        
        server_path = self.launcher_path_edit.text()
        memory = self.memory_edit.text()
        server_type = self.server_type_combo.currentText()
        
        if not os.path.isdir(server_path):
            QMessageBox.critical(self, "错误", "服务器路径无效")
            return
        
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.status_label.setText("🟡 服务器启动中...")
        
        # 移动不兼容模组
        self.move_incompatible_mods(server_path)
        
        # 创建服务器线程
        self.server_thread = ServerThread(server_path, memory, server_type)
        self.server_thread.log_message.connect(lambda msg: self.log_message(msg, True))
        self.server_thread.server_stopped.connect(self.on_server_stopped)
        self.server_thread.start()
        
        self.status_label.setText("🟢 服务器运行中")
        self.log_message("✅ 服务器启动成功", True)
    
    def stop_server(self):
        """停止服务器"""
        if self.server_thread and self.server_thread.isRunning():
            self.status_label.setText("🟡 服务器停止中...")
            self.server_thread.stop_server()
    
    def on_server_stopped(self):
        """服务器停止处理"""
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.status_label.setText("🔴 服务器未运行")
        self.log_message("🔴 服务器已停止", True)
    
    def closeEvent(self, event):
        """关闭事件处理"""
        # 停止服务器
        if self.server_thread and self.server_thread.isRunning():
            self.server_thread.stop_server()
            self.server_thread.wait(3000)  # 等待3秒
        
        # 保存配置
        self.save_config()
        
        event.accept()

def main():
    app = QApplication(sys.argv)
    
    # 设置应用程序属性
    app.setApplicationName("Minecraft 服务器管理器")
    app.setApplicationVersion("2.0")
    
    # 设置暗色主题
    app.setStyle('Fusion')
    
    window = ModernMinecraftGUI()
    window.show()
    
    sys.exit(app.exec())

if __name__ == "__main__":
    main()