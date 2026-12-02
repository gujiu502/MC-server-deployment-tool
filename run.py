"""Minecraft server deployment and launch console."""
from functools import partial
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Event

from PyQt6.QtCore import Qt, QThread, QUrl, QTimer, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIntValidator
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QStyle, QTabWidget, QVBoxLayout, QWidget,
)

import server_tasks as tasks

CONFIG = Path("config.json")
CACHE = Path("cache.json")
ICONS = QStyle.StandardPixmap
STYLE = """
QWidget { background: #111A19; color: #EFF5EF; font-size: 14px; }
QLabel[role="heading"] { font-size: 25px; font-weight: 700; }
QLabel[role="muted"] { color: #C1D1CA; }
QGroupBox { border: 1px solid #35504A; border-radius: 8px; margin-top: 11px; padding: 12px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; font-weight: bold; }
QTabWidget::pane { border: 1px solid #35504A; top: -1px; }
QTabBar::tab { background: #1C2A28; padding: 10px 18px; margin-right: 4px; }
QTabBar::tab:selected { color: #82E0BC; border-bottom: 3px solid #82E0BC; }
QPushButton { background: #21322F; border: 1px solid #4A6860; border-radius: 6px;
              padding: 8px 13px; min-height: 22px; font-weight: bold; }
QPushButton[primary="true"] { background: #82E0BC; color: #111A19; }
QPushButton:hover { border: 1px solid #82E0BC; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border: 2px solid #A9FADF; }
QPushButton:disabled { background: #253431; color: #9AADA6; border: 1px solid #334943; }
QLineEdit, QComboBox, QPlainTextEdit { background: #162320; border: 1px solid #4A6860;
                                     border-radius: 5px; padding: 6px; }
QProgressBar { border: 1px solid #4A6860; text-align: center; }
QProgressBar::chunk { background: #3C9072; }
"""


class Work(QThread):
    status = pyqtSignal(str)
    progress = pyqtSignal(int)
    result = pyqtSignal(object, str)

    def __init__(self, job, parent):
        super().__init__(parent)
        self.job = job

    def run(self):
        try:
            result = self.job(self.progress.emit, self.status.emit)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError, tasks.requests.RequestException) as error:
            detail = getattr(error, "stderr", "") or str(error)
            self.result.emit(None, detail[-1800:])
        else:
            self.result.emit(result, "")


class ServerProcess(QThread):
    line = pyqtSignal(str)
    launched = pyqtSignal()
    exited = pyqtSignal(str)

    def __init__(self, path, memory, flavor, parent):
        super().__init__(parent)
        self.path, self.memory, self.flavor = path, memory, flavor
        self.stop_requested = Event()
        self.process = None

    def run(self):
        message = "已停止"
        try:
            command = tasks.launch_command(self.path, self.memory, self.flavor)
            if self.stop_requested.is_set():
                return
            with subprocess.Popen(command, cwd=self.path, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace", bufsize=1) as process:
                self.process = process
                if self.stop_requested.is_set():
                    self.send_stop()
                else:
                    self.launched.emit()
                for line in process.stdout:
                    self.line.emit(line.rstrip())
                code = process.wait()
                if code and not self.stop_requested.is_set():
                    message = f"Java 进程退出（代码 {code}）"
        except (OSError, ValueError) as error:
            message = f"启动失败：{error}"
        finally:
            self.process = None
            self.exited.emit(message)

    def send_stop(self):
        self.stop_requested.set()
        process = self.process
        if process and process.poll() is None:
            try:
                process.stdin.write("stop\n")
                process.stdin.flush()
            except OSError:
                pass

    def kill_if_running(self):
        process = self.process
        if process and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass


class ServerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Minecraft 服务器管理器")
        self.setWindowIcon(self.style().standardIcon(ICONS.SP_ComputerIcon))
        self.resize(940, 675)
        self.setMinimumSize(650, 520)
        self.deploy_work = self.version_work = self.server = None
        self.closing_after_stop = False
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(21, 19, 21, 20)
        self.heading(layout, "Minecraft 服务器管理器", "管理本机的 Forge 与 Fabric 服务端")
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.make_deploy()
        self.make_launch()
        self.make_files()
        self.load()
        self.apply_action_states()

    def heading(self, layout, title, subtitle):
        heading = QLabel(title)
        heading.setProperty("role", "heading")
        layout.addWidget(heading)
        detail = QLabel(subtitle)
        detail.setProperty("role", "muted")
        detail.setWordWrap(True)
        layout.addWidget(detail)

    def tab(self, label, icon):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        self.tabs.addTab(widget, self.style().standardIcon(icon), label)
        return layout

    def button(self, label, icon, slot, primary=False):
        button = QPushButton(self.style().standardIcon(icon), label)
        button.setProperty("primary", primary)
        button.clicked.connect(slot)
        return button

    def group(self, title, layout):
        box = QGroupBox(title)
        form = QFormLayout(box)
        layout.addWidget(box)
        return form

    def directory(self, title):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        field = QLineEdit()
        field.setAccessibleName(title)
        layout.addWidget(field)
        layout.addWidget(self.button("选择目录", ICONS.SP_DirOpenIcon, partial(self.choose_dir, field, title)))
        return row, field

    def choose_dir(self, field, title):
        folder = QFileDialog.getExistingDirectory(self, title, field.text())
        if folder:
            field.setText(folder)

    @staticmethod
    def flavor():
        picker = QComboBox()
        picker.addItem("Forge", "forge")
        picker.addItem("Fabric", "fabric")
        return picker

    @staticmethod
    def log(layout, title):
        log = QPlainTextEdit()
        log.setReadOnly(True)
        log.document().setMaximumBlockCount(1500)
        log.setPlaceholderText(title)
        log.setAccessibleName(title)
        layout.addWidget(log, 1)
        return log

    @staticmethod
    def split(layout):
        split = QHBoxLayout()
        split.setSpacing(14)
        layout.addLayout(split, 1)
        settings, output = QVBoxLayout(), QVBoxLayout()
        split.addLayout(settings, 5)
        split.addLayout(output, 6)
        return settings, output

    def make_deploy(self):
        layout = self.tab("服务器部署", ICONS.SP_DriveHDIcon)
        settings, output = self.split(layout)
        form = self.group("部署设置", settings)
        self.deploy_type = self.flavor()
        form.addRow("服务器类型", self.deploy_type)
        versions = QWidget()
        row = QHBoxLayout(versions)
        row.setContentsMargins(0, 0, 0, 0)
        self.version = QComboBox()
        self.version.setEditable(True)
        self.version.setAccessibleName("游戏版本")
        row.addWidget(self.version, 1)
        self.refresh_button = self.button("刷新版本", ICONS.SP_BrowserReload, self.refresh_versions)
        row.addWidget(self.refresh_button)
        form.addRow("游戏版本", versions)
        folder, self.install = self.directory("安装目录")
        form.addRow("安装目录", folder)
        self.eula = QCheckBox("我已阅读并接受 Minecraft EULA")
        self.eula.toggled.connect(self.apply_action_states)
        link = QLabel(f'<a style="color:#A9FADF" href="{tasks.EULA}">阅读 EULA</a>')
        link.setOpenExternalLinks(True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        form.addRow(self.eula, link)
        self.deploy_button = self.button("开始部署", ICONS.SP_MediaPlay, self.start_deploy, True)
        settings.addWidget(self.deploy_button)
        settings.addStretch()
        self.progress = QProgressBar()
        self.progress.hide()
        output.addWidget(QLabel("部署日志"))
        self.deploy_log = self.log(output, "部署日志")
        output.addWidget(self.progress)
        self.deploy_status = QLabel("等待部署")
        output.addWidget(self.deploy_status)

    def make_launch(self):
        layout = self.tab("服务器启动", ICONS.SP_MediaPlay)
        settings, output = self.split(layout)
        form = self.group("启动设置", settings)
        folder, self.launch = self.directory("服务器目录")
        form.addRow("服务器目录", folder)
        self.launch_type = self.flavor()
        form.addRow("服务器类型", self.launch_type)
        self.memory = QLineEdit("2048")
        self.memory.setValidator(QIntValidator(512, 262144, self.memory))
        form.addRow("最大内存（MiB）", self.memory)
        row = QHBoxLayout()
        self.start_button = self.button("启动服务器", ICONS.SP_MediaPlay, self.start_server, True)
        self.stop_button = self.button("停止服务器", ICONS.SP_MediaStop, self.stop_server)
        row.addWidget(self.start_button)
        row.addWidget(self.stop_button)
        settings.addLayout(row)
        settings.addStretch()
        self.launch_status = QLabel("未启动")
        output.addWidget(self.launch_status)
        self.launch_log = self.log(output, "服务器日志")

    def make_files(self):
        layout = self.tab("文件管理", ICONS.SP_DirIcon)
        folders = QGridLayout()
        folders.setSpacing(12)
        layout.addLayout(folders)
        for index, (label, subfolder, hint) in enumerate((
            ("打开模组目录", "mods", "mods · 已安装的模组"),
            ("打开世界目录", "world", "world · 默认世界存档"),
            ("打开服务器目录", "", "启动页面所选的服务器目录"),
            ("打开配置目录", "config", "config · 服务端配置"),
        )):
            card = QGroupBox(hint)
            content = QVBoxLayout(card)
            content.addWidget(self.button(label, ICONS.SP_DirOpenIcon, partial(self.open_dir, subfolder)))
            folders.addWidget(card, index // 2, index % 2)
        self.scan_button = self.button("检查 OptiFine 模组", ICONS.SP_FileDialogContentsView, self.scan_mods)
        layout.addWidget(self.scan_button)
        self.file_log = self.log(layout, "文件管理日志")

    def apply_action_states(self):
        self.deploy_button.setEnabled(self.eula.isChecked() and self.deploy_work is None)
        self.refresh_button.setEnabled(self.version_work is None and self.deploy_work is None)
        self.deploy_type.setEnabled(self.deploy_work is None)
        self.version.setEnabled(self.deploy_work is None)
        self.eula.setEnabled(self.deploy_work is None)
        self.start_button.setEnabled(self.server is None)
        self.stop_button.setEnabled(self.server is not None and not self.server.stop_requested.is_set())

    def load(self):
        self.install.setText(str(Path.cwd()))
        self.launch.setText(str(Path.cwd()))
        versions = list(tasks.OFFLINE_VERSIONS)
        try:
            cached = json.loads(CACHE.read_text(encoding="utf-8")).get("minecraft_versions")
            if isinstance(cached, list) and all(isinstance(value, str) for value in cached):
                versions = cached or versions
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, AttributeError) as error:
            self.deploy_log.appendPlainText(f"无法读取版本缓存：{error}")
        self.version.addItems(versions)
        try:
            config = json.loads(CONFIG.read_text(encoding="utf-8"))
            for field, key in ((self.install, "install_path"), (self.launch, "launcher_path"), (self.memory, "memory")):
                value = config.get(key)
                if isinstance(value, (str, int)):
                    field.setText(str(value))
            for field, key in ((self.deploy_type, "deploy_type"), (self.launch_type, "launch_type")):
                index = field.findData(config.get(key))
                if index >= 0:
                    field.setCurrentIndex(index)
        except FileNotFoundError:
            pass
        except (OSError, TypeError, ValueError, AttributeError) as error:
            self.deploy_log.appendPlainText(f"无法读取设置：{error}")

    def refresh_versions(self):
        work = Work(lambda progress, message: tasks.get_versions(), self)
        self.version_work = work
        work.result.connect(self.set_versions)
        work.finished.connect(self.version_refresh_finished)
        self.deploy_status.setText("正在刷新版本…")
        self.apply_action_states()
        work.start()

    def set_versions(self, versions, error):
        if error or not versions:
            self.deploy_status.setText("刷新失败 · 可继续使用缓存版本")
            self.deploy_log.appendPlainText(error or "未返回可用版本")
            return
        current = self.version.currentText()
        self.version.clear()
        self.version.addItems(versions)
        if current:
            self.version.setEditText(current)
        self.deploy_status.setText("版本列表已更新")
        try:
            tasks.save_json(CACHE, {"minecraft_versions": versions})
        except OSError as error:
            self.deploy_log.appendPlainText(f"无法保存版本缓存：{error}")

    def version_refresh_finished(self):
        self.version_work.deleteLater()
        self.version_work = None
        self.apply_action_states()

    def alert(self, title, error):
        QMessageBox.warning(self, title, str(error))

    def start_deploy(self):
        if self.deploy_work is not None or not self.eula.isChecked():
            return
        version = self.version.currentText().strip()
        if not re.fullmatch(r"[0-9][0-9A-Za-z._-]{0,31}", version):
            self.alert("版本无效", "请输入有效的 Minecraft 版本号。")
            return
        try:
            path = tasks.existing_dir(self.install.text())
            if any(path.iterdir()):
                raise ValueError("请选择一个空目录。")
        except (OSError, ValueError) as error:
            self.alert("目录无效", error)
            return
        flavor = self.deploy_type.currentData()
        self.deploy_work = Work(lambda progress, message:
                                tasks.deploy(version, flavor, path, progress, message, True), self)
        self.deploy_work.progress.connect(self.progress.setValue)
        self.deploy_work.status.connect(self.deploy_log.appendPlainText)
        self.deploy_work.result.connect(partial(self.deploy_done, path, flavor))
        self.deploy_work.finished.connect(self.deploy_finished)
        self.deploy_status.setText("正在下载并安装…")
        self.progress.setValue(0)
        self.progress.show()
        self.apply_action_states()
        self.deploy_work.start()

    def deploy_done(self, path, flavor, result, error):
        if error:
            self.deploy_status.setText("部署失败 · 查看部署日志")
            self.deploy_log.appendPlainText(error)
        else:
            self.deploy_status.setText("部署完成")
            self.deploy_log.appendPlainText(f"服务端文件已保存：{path}")
            self.launch.setText(str(path))
            self.launch_type.setCurrentIndex(self.launch_type.findData(flavor))

    def deploy_finished(self):
        self.deploy_work.deleteLater()
        self.deploy_work = None
        self.progress.hide()
        self.apply_action_states()

    def start_server(self):
        if self.server is not None:
            return
        try:
            path = tasks.existing_dir(self.launch.text())
            if not self.memory.hasAcceptableInput():
                raise ValueError("最大内存须为 512 至 262144 MiB。")
        except (OSError, ValueError) as error:
            self.alert("启动设置无效", error)
            return
        self.server = ServerProcess(path, int(self.memory.text()), self.launch_type.currentData(), self)
        self.server.line.connect(self.launch_log.appendPlainText)
        self.server.launched.connect(self.server_launched)
        self.server.exited.connect(self.server_exited)
        self.server.finished.connect(self.server_finished)
        self.launch_status.setText("正在启动 Java…")
        self.apply_action_states()
        self.server.start()

    def server_launched(self):
        if not self.server.stop_requested.is_set():
            self.launch_status.setText("Java 进程已启动 · 就绪状态请看日志")

    def stop_server(self):
        if self.server is None or self.server.stop_requested.is_set():
            return
        self.launch_status.setText("正在停止服务器…")
        self.server.send_stop()
        QTimer.singleShot(12000, self.server.kill_if_running)
        self.apply_action_states()

    def server_exited(self, message):
        self.launch_status.setText(message)
        self.launch_log.appendPlainText(message)

    def server_finished(self):
        self.server.deleteLater()
        self.server = None
        self.apply_action_states()
        if self.closing_after_stop:
            self.close()

    def open_dir(self, subfolder):
        try:
            base = tasks.existing_dir(self.launch.text())
            dest = base / subfolder
            if not dest.is_dir():
                raise FileNotFoundError(f"目录尚未创建：{dest}")
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(dest))):
                raise OSError("系统未能打开文件夹。")
            self.file_log.appendPlainText(f"已打开：{dest}")
        except (OSError, ValueError) as error:
            self.alert("无法打开目录", error)

    def scan_mods(self):
        try:
            base = tasks.existing_dir(self.launch.text())
            matches = tasks.inspect_optifine(base)
            if not matches:
                QMessageBox.information(self, "模组检查完成", "没有发现名称含 OptiFine 的 JAR。")
                return
            prompt = "\n".join(p.name for p in matches[:15])
            if len(matches) > 15:
                prompt += f"\n另有 {len(matches) - 15} 项。"
            question = QMessageBox(QMessageBox.Icon.Warning, "发现可能不兼容的模组",
                                   f"把这些文件移到 incompatible_mods？\n\n{prompt}", parent=self)
            move = question.addButton("移到隔离文件夹", QMessageBox.ButtonRole.AcceptRole)
            cancel = question.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            question.setDefaultButton(cancel)
            question.exec()
            if question.clickedButton() == move:
                moved, conflicts = tasks.quarantine(base, matches)
                self.file_log.appendPlainText(f"已移动 {len(moved)} 项，保留 {len(conflicts)} 个同名文件。")
                if conflicts:
                    self.file_log.appendPlainText("请手动检查同名文件：" + "、".join(conflicts))
        except (OSError, ValueError) as error:
            self.alert("模组检查失败", error)

    def closeEvent(self, event):
        if self.deploy_work is not None or self.version_work is not None:
            self.alert("任务执行中", "请等待当前任务完成后退出。")
            event.ignore()
            return
        if self.server is not None:
            choice = QMessageBox.question(self, "停止服务器并退出", "是否停止服务器并退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if choice == QMessageBox.StandardButton.Yes:
                self.closing_after_stop = True
                self.stop_server()
            event.ignore()
            return
        try:
            tasks.save_json(CONFIG, {"install_path": self.install.text(), "launcher_path": self.launch.text(),
                                     "deploy_type": self.deploy_type.currentData(), "launch_type": self.launch_type.currentData(),
                                     "memory": self.memory.text()})
        except OSError as error:
            self.alert("设置保存失败", error)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Minecraft 服务器管理器")
    app.setApplicationVersion("2.1")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = ServerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
