# 方法与代码参考

以下链接指向研读时的提交，方便回看实现。各项目有各自的授权条款。当前 Skill 的脚本独立编写，运行不依赖这些仓库或第三方服务。

| 项目与入口 | 有用的做法 | 在这里如何应用 |
| --- | --- | --- |
| [codex-motion · 分格](https://github.com/darialan/codex-motion/blob/9928b2eeef0d8e435f3686a45d6428be8cffa9c7/scripts/split_pose_sheet.py#L65-L124) | 保留动作格的顺序和端点 | plan.py 按累计边界取整，支持奇数尺寸与格间空隙 |
| [VidGen · 动画镜头](https://github.com/codarella/VidGen/blob/8a32fbc9777da8f8a2ff1318f464381f6dfe61cb/remotion-composer/src/components/AnimeScene.tsx#L160-L214) | 镜头内部使用自己的时长 | film.py 把绝对帧号转成镜头时间，快门采样在切点截断 |
| [hbg-classical-poem-silk-video · 检查成片](https://github.com/Mr-funny/hbg-classical-poem-silk-video/blob/3326843a10bd398ec710f13ad58705e552c1c757/skill/classical-poem-silk-video/scripts/final_media_qa.sh#L16-L44) | 检查暗帧、声音和抽帧 | qa.py 全片解码，按指定动作点补查 |
| [lianhuanhua-skills · 分组](https://github.com/littlewindy123/lianhuanhua-skills/blob/244675ac1645765e08ac7395d0e0c32fcaf7af8b/plugins/lianhuanhua/skills/lianhuanhua/scripts/lianhuanhua/storyboard.py#L31-L52) | 按语气和时长组织段落 | 先看表演和停顿，再用整数帧装配镜头 |
| [vox-director-codex · 依赖校验](https://github.com/kakaxi12/vox-director-codex/blob/f54e093b0bf0ce1e8d56bc09270999909e52c4fb/vox-director/scripts/validate_project.py#L75-L160) | 明确每步需要的图层和资产 | 预先检查路径、文件指纹和镜头引用 |
| [huobao-drama · 分镜绑定](https://github.com/chatfire-AI/huobao-drama/blob/89f6571ecd8f439a2b33c14a77548eeb408f1932/backend/src/agents/tools/storyboard-tools.ts#L107-L140) | 按层级绑定场景、角色和道具 | 每一镜用独立的 uses 和 bindings 关联本地资产 |
| [video-gen-skill · 节拍](https://github.com/vincentfranstyo/video-gen-skill/blob/1a14f3cc6d2a0e2b2794e388c670f8ac742295e1/skills/video/kit/beats.py#L27-L50) | 从频谱变化找起音 | 分频能量与局部中位数给出重音候选，最终由人选定落点 |

## 角色运动

手臂使用带肘部方向的两段逆运动学。连续衣物按多根骨骼的权重组合，再用带软位置约束的泊松解算平衡局部边长和目标姿态。刚性附件使用骨骼矩阵。局部网格没有翻面也不能保证没有遮挡或滑动，仍需看固定机位。
