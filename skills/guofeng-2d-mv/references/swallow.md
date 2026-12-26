# 燕回 · 连续表演

示例资源位于 [assets/demo](../assets/demo/recipe.json)。在该技能根目录执行命令，使用 Python 3.10 或以上、OpenGL 3.3 与 [依赖](../scripts/requirements.txt)。当前在 Windows 上测试过。输入来自本地文件。

```shell
python -m pip install -r scripts/requirements.txt
python -X utf8 -B scripts/selftest.py
python -X utf8 -B scripts/demo.py my-scene --view wide --compare
```

在 my-scene 中查看 demo.mp4、locked.mp4 和 review.html。审片页可用 L 循环出手，空格暂停，左右键逐帧。两个视频共享动作，固定机位版关掉相机运动。没有对白、音效与配乐。这个例子故意保持一个镜头。也可以用 `--view draft` 快速测试，`--view full` 输出 1920×1080，`--view long` 输出 720×1560。每次 demo.py 都要一个新目录。只复制模板时用 `--prepare`。

## 改一下手势

1. 打开工作目录里的 rig.json。找到 id 为 yan 的层，查看 ik 中 upper 为 cast 的那组。target 每行是秒、X、Y、Z。在 1.60 秒的腕点把 Y 从 172 改为 200，X、Z 与其余姿势不变。手会在发力时略向下。
2. 回到 Skill 根目录，使用新的计划和输出名。解剖长度由两个骨段的静止点确定。若出现 unreachable wrist，缩小目标移动距离，检查肘部 pole，避免越过肩腕连线。
3. 对比 F73、F87、F96 和 F163。关注指尖朝向、腕点是否有跳变、发尾是否拖着衣袖。换图后按自己的画重新标定关节和权重。

```shell
python -X utf8 -B scripts/assemble.py my-scene/recipe.json my-scene/retake.json
python -X utf8 -B scripts/layers.py my-scene/retake.json my-scene/contact --stills 73 87 96 163
python -X utf8 -B scripts/layers.py my-scene/retake.json my-scene/retake.mp4 --view wide
python -X utf8 -B scripts/qa.py my-scene/retake.mp4 --plan my-scene/retake.json --report my-scene/retake-check.json
python -X utf8 -B scripts/rig_audit.py my-scene/retake.json yan --rig gesture
```

## 参数和取舍

- 场景 4.5 秒，60 fps。角色的两节手臂在三维关节空间内反解，指形已经画在原图上。发束、衣襟与红绸按分段骨链追随身体。
- 画面中有 26 根自定义骨骼。在角色层的局部网格上应用软约束以减少扯裂。网格检查根据透明度抽样，不判断关节形体是否自然。
- 切长屏时，layers 内每个物体和 views 中的相机可以独立改位置。新画幅的 box 需要匹配实际视频宽高比。
- 示例使用原画可见的一面。转身到背面、五指分合、人与兵器接触要增加原画、拆层或定制几何。
