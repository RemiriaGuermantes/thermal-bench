随软件分发的字体
==================

本目录中的字体随测热导台分发，不要求用户预先安装，也不会永久写入系统
字体目录。Windows 使用 GDI AddFontResourceExW(FR_PRIVATE) 在当前进程内
临时注册；Linux 在创建 Tk 之前生成私有 fontconfig 配置，把 fonts/ 和
系统字体目录一起加载。运行 thermal_gui.py 时自动完成。Linux 私配置默认
写在 ~/.cache/thermal-bench/fontconfig/（写失败时回退到临时目录）；如果
环境已设置 FONTCONFIG_FILE，程序保留该配置，不再覆盖。

字体文件
--------
  SourceHanSerifCN-VF.otf   思源宋体 CN VF（可变字体，含多档字重）
  Cardo-Regular.ttf         Cardo Regular
  Cardo-Bold.ttf            Cardo Bold
  Cardo-Italic.ttf          Cardo Italic

当前界面（ui/theme.py）：简体中文/繁體中文的标签、按钮、表格、对话框
和报告使用思源宋体 SemiBold 字重。Windows 上通过本地化的
「思源宋体 CN VF SemiBold」字族暴露；Linux 上使用可变字族
「Source Han Serif CN VF」，并由私有 fontconfig 规则把 regular 请求映射
到 demibold 实例。英文/德文界面则全部使用「Cardo Bold」：标签、标题、
按钮、表格、对话框、报告预览和 JSON 配置编辑器都用 Cardo；数字读数也
使用 Cardo Bold。Cardo 不含汉字，英文/德文界面里用户自己保存的中文名称
（例如材料名、会话名）会由系统字体回退显示，以保证文字可读。中文界面的
JSON 配置编辑器在 Windows 使用 Consolas，在 Linux 使用 DejaVu Sans Mono。
Cardo Regular/Italic 一并打包，供回退或后续排版使用。

许可证
------
  SourceHanSerif-OFL.txt    思源宋体的 SIL Open Font License 1.1
  Cardo-OFL.txt             Cardo 的 SIL Open Font License 1.1

项目来源
--------
  Source Han Serif：https://github.com/adobe-fonts/source-han-serif
  Cardo：https://github.com/google/fonts/tree/main/ofl/cardo

分发时请将本目录中的字体文件和对应许可证一起保留。字体文件本身未作修改。
