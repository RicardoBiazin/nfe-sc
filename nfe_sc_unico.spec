# Versão em ARQUIVO ÚNICO (roda de pasta de rede / Google Drive):
#   pyinstaller nfe_sc_unico.spec  ->  dist/NFe_SC.exe
# O .exe extrai o Python e as DLLs para a pasta temporária LOCAL antes de iniciar.
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

a = Analysis(
    ["main.py"],
    datas=[("schemas", "schemas"), ("recursos", "recursos")] + collect_data_files("brazilfiscalreport")
          + collect_data_files("fpdf"),
    hiddenimports=collect_submodules("keyring.backends") + ["win32ctypes.core"]
                  + collect_submodules("brazilfiscalreport"),
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="NFe_SC",
          console=False, upx=False, icon="recursos/icone.ico", runtime_tmpdir=None)
