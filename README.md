# 国风 2D 动画 MV · 人物表演版

给一张透明立绘标出肩、肘和腕，指定指尖要去的方向。让衣带与发尾稍晚追上，再关掉运镜检查表演。适合单镜头人物动作、分层动画和 2.5D 国风 MV。

**[下载 Skill ZIP](https://github.com/shinystar09/guofeng-2d-mv/releases/download/v2.0.0/guofeng-2d-mv.zip)**　·　[60 fps 横屏样片](https://github.com/shinystar09/guofeng-2d-mv/releases/download/v2.0.0/yanhui-wide.mp4)　·　[直立长屏](https://github.com/shinystar09/guofeng-2d-mv/releases/download/v2.0.0/yanhui-long.mp4)　·　[固定机位](https://github.com/shinystar09/guofeng-2d-mv/releases/download/v2.0.0/yanhui-locked.mp4)　·　[另一套 · 原画剪辑版](https://github.com/shinystar09/guofeng-2d-mv-classic)

![燕回 · 人物表演版动态预览](docs/preview.webp)

《燕回》是为这套工具绘制的原创演示。上方动图以 16 fps 预览，下载版为 4.5 秒、270 帧、无声。整段只有一个镜头，用 26 根骨骼控制两段手臂、头、腿、马尾与衣带。收腕、发力和滑行可以独立调整。 [查看原画与 ImageGen 提示词](docs/prompts.md)

## 选哪一套

| 想做的画面 | 推荐 | 关键素材 |
| --- | --- | --- |
| 多个姿势、回忆切镜、对话停格、踩点出招 | [原画剪辑版](https://github.com/shinystar09/guofeng-2d-mv-classic) | 画格或单张原画、镜头表，可选音轨 |
| 在一个镜头里连续抬臂、回身、发尾跟随 | [人物表演版](#快速试用) | 透明人物、场景底图、骨骼和动作参数 |

两套可以并存，互不依赖。本版使用桌面 OpenGL 3.3。单张立绘只能提供已有的可见面。大转身、掌心翻到手背或角色交叉遮挡时，需要补画或分件。

## 快速试用

准备 Python 3.10 或以上，建议先启用独立虚拟环境。需要可创建 OpenGL 3.3 上下文的图形驱动。优先使用 PATH 中有 libx264 与 AAC 的 FFmpeg，未找到时使用 imageio-ffmpeg。示例包含所需的原画和参数，无需模型密钥。在 Windows 与 Intel Iris Xe 上完成过测试。

```shell
git clone --depth 1 --branch v2.0.0 https://github.com/shinystar09/guofeng-2d-mv.git
cd guofeng-2d-mv/skills/guofeng-2d-mv
python -m pip install -r scripts/requirements.txt
python -X utf8 -B scripts/selftest.py
python -X utf8 -B scripts/demo.py my-take --view wide --compare
```

打开 `my-take/review.html`。在相同帧切换运镜版和固定机位，按空格暂停，方向键逐帧，L 循环出手。`mesh.json` 给出局部网格形变检查。 每次运行示例请换一个输出目录，防止覆盖改好的镜头。只想复制模板可运行 `python scripts/demo.py my-project --prepare`。

| `--view` | 文件尺寸 | 用法 |
| --- | --- | --- |
| draft | 640 × 360 | 快速试样 |
| wide | 1280 × 720 | 横屏示例 |
| full | 1920 × 1080 | 全高清输出 |
| long | 720 × 1560 | 9∶19.5 直立长屏 |

## 安装到 Codex

从 [Release](https://github.com/shinystar09/guofeng-2d-mv/releases/tag/v2.0.0) 下载 `guofeng-2d-mv.zip`，解压后把名为 `guofeng-2d-mv` 的整层文件夹放入 `$CODEX_HOME/skills/`。未设置 CODEX_HOME 时使用 `~/.codex/skills/`。已有同名技能时先保留自己的修改。安装后重新启动 Codex，在新对话中试试下面的请求。

> 使用 $guofeng-2d-mv 用我的人物立绘做一段沉肩、抬腕、挥指的连续动作。先给我固定机位净版，再出横屏和长屏，用审片页对照同一帧。

仓库里的技能入口为 [skills/guofeng-2d-mv/SKILL.md](skills/guofeng-2d-mv/SKILL.md)。ZIP 只含这一套技能及演示资源。可从 [燕回练习](skills/guofeng-2d-mv/references/swallow.md) 开始，改变腕点高度，再查看 [骨架和关节参数](skills/guofeng-2d-mv/references/bones.md)。

## 工作方式与限制

- [制作与验收](skills/guofeng-2d-mv/references/production.md) 介绍重音候选、整数帧剪辑、音轨采样、图层合成与离线审片。
- [角色与原画](skills/guofeng-2d-mv/references/art.md) 介绍怎样区分造型基准、姿势参考和需要补画的区域。
- [技术参考](docs/research.md) 记录制作流程参考的七个独立项目。渲染时不安装这些项目。
- 脚本仅读取本地素材。人物生成、音乐创作与配音可以事先准备，示例运行不会代为下载素材、调外部视频服务或发布作品。
- 新的原画要重新核对构图、支点与权重。更换输出分辨率不会增加原画本身的细节。
