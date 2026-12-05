Index 面板 —— Windows 安装包
============================

安装
----
1. 运行 Index-Setup-<版本>.exe。
2. 默认装到 %LOCALAPPDATA%\Programs\Index（当前用户，不需要管理员）。
   想装成全机器可用：Index-Setup-<版本>.exe /ALLUSERS
3. 装完桌面会生成「Index 面板」图标，双击即可。

装出来的结构
------------
<安装目录>\               <- 文库根：把你的社团目录直接放在这里
    _app\                 <- 程序目录（不要单独挪走里面的东西）
        Index Desktop.exe
        app.py  VERSION  config.json  meta.db
        runtime\          <- 自带 Python 3.13 + 全部依赖，无需另装 Python
        static\ panel\ routes\ services\ ...

第一次启动
----------
外壳会自动拉起后台服务（默认 127.0.0.1:8765），然后开窗口。
文库根默认就是安装目录本身；把作品文件夹放进 <安装目录>\<社团名>\ 就会
被扫到。想改文库根、端口、令牌，用面板的「设置」页，或直接编辑
<安装目录>\_app\config.json（改完重启程序）。

依赖说明（都已打进包里，不必另装）
----------------------------------
- CPython 3.13.7（embeddable）+ Flask / Waitress / Pillow / numpy /
  OpenCV(headless) / onnxruntime / rapidocr / rarfile / qrcode / jmcomic
- UnRAR.exe（WinRAR 官方命令行解包器，只用来读 .rar/.cbr 里的封面）
- Microsoft Edge WebView2 Runtime —— 这一个是系统组件，安装程序会检查；
  缺了会提示你先装（Windows 11 一般自带）。

卸载
----
「设置 → 应用」里卸载，或运行安装目录下的 unins000.exe。
卸载只清理 _app\_logs / _cache / _state，**不动**你的 config.json、meta.db
和任何作品目录。

常见问题
--------
Q: 双击没反应 / 窗口白屏？
A: 多半是缺 WebView2 Runtime。装一个 Evergreen Standalone Installer 再来。

Q: 提示端口被占用？
A: 面板会退到 8766；也可以在设置页改成别的端口。

Q: 想换 Python 版本 / 加第三方库？
A: 把 _app\runtime\ 换成你自己的 embeddable 发行版，注意 python313._pth
   里要有 `Lib\site-packages` 这一行，且不要加 `import site`（会串到用户
   目录里的 site-packages）。
