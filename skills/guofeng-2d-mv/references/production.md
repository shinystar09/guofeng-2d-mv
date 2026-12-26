# 本地制作与验收

## 环境

脚本只走本地合成，无需接入外部视频服务。需要可用的桌面 OpenGL 3.3 环境、Python、FFmpeg 与 [Python 依赖](../scripts/requirements.txt)。先检查当前环境。缺包时在项目隔离环境安装。FFmpeg 首选 PATH，找不到时使用 imageio-ffmpeg 内置版。测试机为 Windows、Intel Iris Xe、Python 3.14。

下文 PowerShell 的 `$S` 指向本 Skill 的 scripts 目录。若使用项目内的脚本副本，改用那份目录。

```powershell
$HomeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$S = Join-Path $HomeDir 'skills/guofeng-2d-mv/scripts'
python -X utf8 -B "$S/selftest.py"
python -X utf8 -B "$S/plan.py" assets/grid.png --sheet 2 2
python -X utf8 -B "$S/plan.py" assets/music.wav --peaks 60
```

分格返回坐标 `[左,上,右,下]`，右、下不含在内。支持 `--trim` 外沿和 `--gap` 格间距。重音候选基于分频能量的局部上升，只辅助确定落点，不能自动判断歌词、情绪或发力方向。

## 制作新的图层镜头

准备 [rig.json](bones.md) 及其引用的本地原画，在同一个目录存以下 recipe.json。每段 rig 记录自己在镜头内的时间。版本 1 支持连续硬切，跨镜转场可在一个 rig 内为相邻两层安排曝光区间，避免多算时长。

```json
{
  "fps": 60,
  "views": {"wide":[1920,1080]},
  "assets": {
    "storm":{"path":"assets/cloud.png","source":"自有背景"},
    "actor":{"path":"assets/actor.png","source":"已确认造型的透明人物层","alpha":true},
    "rise":{"path":"rig.json","source":"本镜骨架与动作"}
  },
  "shots":[{"id":"rise","rig":"rise","action":"先沉肩，再提臂，衣袂稍后跟上","shutter":0.32}],
  "marks":[{"frame":42,"action":"抬臂"}]
}
```

```powershell
python -X utf8 -B "$S/assemble.py" recipe.json plan.json
python -X utf8 -B "$S/plan.py" plan.json
python -X utf8 -B "$S/layers.py" plan.json frames --stills 0 42 90 --half
python -X utf8 -B "$S/layers.py" plan.json clean.mp4 --clean --mute
python -X utf8 -B "$S/layers.py" plan.json main.mp4 --view wide --crf 15
python -X utf8 -B "$S/qa.py" main.mp4 --plan plan.json --view wide --report check.json --board board.jpg
python -X utf8 -B "$S/rig_audit.py" plan.json hero --rig rise
```

- assemble 只在配方旁新建计划，避免覆盖。镜头封装各自需要的素材 ID 和 `bindings` 映射，写入 PNG 原始尺寸、文件散列与累计帧段。修改原画或动作后，审阅变化并重新生成新计划文件。视频已存在时默认拒绝改写。仅对本次确认可以刷新的输出使用 `--replace`。
- 计划用绝对整数帧，区间 `[start,stop)`。第零帧对应零秒。每个镜头 `uses` 绑定资产，`renderer` 为显式注册的渲染类名。宽高为偶数。不要把时间戳、帧号、采样点数混用。
- 有音轨时先将本地授权音频整理为可读的 WAV 或 FLAC，在 assets 里登记。例如在配方加入 `"tracks":[{"asset":"mix","start":0,"stop":120,"in":1.4,"gain":0.9,"fade":0.04}]`。这里 in 是源内起秒，fade 是首尾淡化秒数，其他两个边界是影片帧。音轨支持叠加，按视频帧映射到 48 kHz 进行混音，保留 AAC 余量。对白和音乐的让位需单独做好，若要字幕，先校对时间、角色和原句，再制作 ASS 或透明字幕层。本工具不下载音乐，不抽取台词，不合成声音。
- 净版关闭标为 fx 的层和相机关键帧。半尺寸只供预览。逐帧复查可用 `--stills 205 206 207`。正式版用每个镜头配置的 samples，可用 `--samples 1` 排查运动模糊。快门只在镜头内对相邻子时刻重新求姿态，不跨剪辑点采样。
- 交付前对每个版本跑 qa。无音轨版本加 `--mute`。解码后检查输出帧数、PTS、相邻亮度平面完全相同帧、暗帧、音轨起点与时长。AAC 编码常有不足一帧的尾部填充。亮度差值最高的帧需结合动作检查，镜头切点和特效都会放大差值。可以加 `--roi 左 上 右 下` 看指定矩形。
- `rig_audit.py` 适用于启用 stiffness_px 的单张透明角色层。比较约束前后的可见网格边长与局部 XY 朝向。该指标不代表屏幕遮挡、所有视角或肌肉发力正确。另查指缝、袖口和跨镜造型，至少核对一张最快帧和其前后帧。

## 定制表演镜头

处理关节联动、眼睑开合、面部受光等超出图层参数的镜头时，在项目中写可信的 Python 类。入口在 scripts 已加入 sys.path 的条件下调用 `film.cli(path, {"hand":Hand, "layers":Layers})`。不从外来 JSON 执行代码。

- `Hand(stage, assets, view, clean)` 中的 assets 是镜头已绑定的本地路径表。构造时载入贴图与 GL 程序。固定逻辑尺寸建立 `motion.Lens`，传入 `lens.ndc()` 和 `lens.f` 给着色器。坐标左上原点，正 Z 向观众。UV 使用同一方向，避免重复上下翻转。
- `frame(t)` 接收镜头内秒数，返回帧缓冲。调用 `stage.begin()`，按背到前绘制，透明纹理经预乘过滤，`stage.blend()` 用 ONE 与 ONE_MINUS_SRC_ALPHA。每次按绝对时间取样，避免调用顺序改变动画。
- `motion.arm_ik(shoulder,wrist,pole,upper,lower)` 返回肘、可达腕和距离误差。pole 避开肩腕连线，逐帧检查骨长、折腕和方向突变。固定点用同一套关节矩阵投影，局部姿态的特效也使用相同坐标。
- `samples(t)` 可按局部速度动态增加采样。先解决轨迹，随后处理曝光。时间轴变化会影响声音对位。导出后重新验收。

## 变更与审片

替换某份素材前，保留原工程与计划，再复制到工作目录。只更新经过检查的文件指纹。修改 rig 的时长、资产绑定或图像尺寸时重新装配整个计划。

```powershell
python -X utf8 -B "$S/plan.py" plan.json --rebind next.json --accept rise
python -X utf8 -B "$S/review.py" review.json review.html
```

下面是一个审片配方。输出 HTML 与视频放在同一目录，浏览器本地打开。review.json 可以放在项目目录。页面包含缩略图和控制逻辑，引用旁边的 MP4，搬家时带上视频。

```json
{
  "title":"提臂 · 动作审片",
  "loop":[26,104,"循环抬臂"],
  "versions":[
    {"name":"动作净版","file":"clean.mp4","poster":72,
     "marks":[[0,"起始"],[26,"预备"],[42,"抬臂"],[65,"出袖"],[90,"定势"],[119,"落定"]]},
    {"name":"成片","file":"main.mp4","poster":72}
  ]
}
```

支持 1 至 5 个相同整数帧率的版本，可混用横屏与长屏。marks 为从零开始的帧号、短标签，可附第三项作为缩略图的像素框。未提供 marks 时取六个等距帧。loop 是所有版本都有的左闭右开区间和按钮标题，可以省略。空格播放或暂停，方向键逐帧，L 切换循环。切版会保留共有帧，若当前帧超过下一版长度则回到开头。浏览器循环受解码和屏幕刷新限制，诊断具体帧仍以 `--stills` 和 `qa.py` 为准。