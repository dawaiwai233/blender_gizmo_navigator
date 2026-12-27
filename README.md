# Gizmo Navigator

在 Blender 的 3D 视图中，用右键拖动轴向球、放大镜和手掌，即可在场景里行走、调整镜头透视，或绕目标构图。也可以用快捷键从视图任意位置开始导航。进入相机视图后，操作会直接调整当前相机。

**[下载 Gizmo Navigator 1.37.0 安装包](https://github.com/dawaiwai233/blender_gizmo_navigator/raw/refs/heads/main/GizmoNavigator-1.37.0.zip)** · Blender 4.5 及以上 · [English quick start](#english-quick-start)

| Walk · 在场景中行走，右下角显示碰撞调试信息 | Orbit · 绕白色圆环标记的支点观察模型 |
| --- | --- |
| ![Walk 模式的身高、倾斜角、准星和碰撞信息](docs/walk.png) | ![从侧面绕观察支点查看模型](docs/orbit.png) |

## 安装

1. 下载上方的 `GizmoNavigator-1.37.0.zip`，保留 ZIP 格式。GitHub 的 **Code → Download ZIP** 包含整个开发仓库，无法直接安装。
2. 打开 Blender 的 **编辑 → 偏好设置 → 获取扩展**，从右上角菜单选择 **从磁盘安装（Install from Disk）**。
3. 选择安装包，确认安装。在 **插件（Add-ons）** 中搜索 **Gizmo Navigator**，确认已启用。

## 快速上手

| 右键拖动的图标 | 在视图内直接启动 | 操作 |
| --- | --- | --- |
| 轴向球 · Rotate View | `Alt + 右键` | 原地转头，用 `WASD` 移动 |
| 放大镜 · Zoom View | `Shift + Alt + 右键拖动` | 调整焦距，按 `Tab` 切换变焦模式 |
| 手掌 · Pan View | `Shift + Alt + 中键` | 左右平移、前后推拉，按住 `Tab` 环绕 |

拖动时松开启动键确认，按 `Esc` 撤销本次操作。轴向球和手掌的视图快捷键还支持 **Click or Drag**。单击组合键后可以松手继续导航，默认用左键或 `Enter` 确认，右键或 `Esc` 取消。启动组合中的修饰键松开再按才会触发导航中的功能。

### Rotate View · 行走与飞行

- `G` 或双击空格切换 Walk / Fly。用滚轮调速，按住 `Shift` 加速、`Alt` 减速，双击方向键也能冲刺。
- **Walk** 沿地面行走，空格跳跃，按住连续跳跃。`E / Q` 调整身高，`H` 恢复默认身高，`C` 切换碰撞。
- **Fly** 沿视线自由移动，`E` 或空格上升，`Q` 下降。
- 按住 `Ctrl` 微调视角。按住 `Tab` 左右移动鼠标来滚转，配合 `Shift` 吸附角度。按 `Z` 立即回正画面。

### Zoom View · 希区柯克变焦

选中主体，在透视视图中右键拖动放大镜。默认的 **Dolly Zoom** 会同时改变焦距和机位，让目标所在深度的画面倍率保持稳定。下图中猴头的大小接近，背后的廊柱间距和远端开口却有明显变化。

| 26 mm · 近机位 | 68.9 mm · 远机位 |
| --- | --- |
| ![26 mm 广角下的廊柱透视](docs/wide.png) | ![68.9 mm 下相同主体的背景透视](docs/tele.png) |

- 轻按 `Tab` 切换普通变焦和 Dolly Zoom。按住 `Tab` 拖动可临时切换，松开后继续使用原模式。
- 按 `T` 在选中项、3D 游标和画面中心表面之间切换。选区为空时优先用可见的活动物体，再回退到 3D 游标。
- 按住空格查看原构图，松开继续调整。按住 `Shift` 微调、`Ctrl` 吸附，也可以直接输入焦距。`Backspace` 删除输入的数字，未输入时恢复默认焦距。拖动方向遵循 Blender 的 **Zoom Axis**。

### Pan View · 推拉与环绕

左右拖动可横移，上下拖动可前后移动。按住空格切换到画面平面内的平移，配合 `Shift / Alt` 加速或减速。将准星对准感兴趣的位置，按住 `Tab` 拖动来环绕，配合 `Ctrl` 微调。在 **Orbit Pivot** 中可以指定支点的选取方式。

## 设置与碰撞

- 在插件偏好设置的 **Keymap** 中自定义启动和操作按键。将某一项启动键设成无修饰键的右键后，插件会使用 **Drag**。在支持的默认键位中，单击松开仍打开上下文菜单。已有自定义右键操作可能优先响应。
- **Rotate View → Walk & Fly** 可调节身高、步高、跳跃和镜头运动。**Ground Level** 默认使用世界 Z = 0 作为虚空中的备用地面，可修改或关闭。实际模型地面优先。
- 在场景属性的 **Gizmo Navigator → Collision Linking** 中指定参与或排除碰撞的物体和集合。打开 **Walk & Fly → Collision → Debug View** 可检查脚下、墙面和头顶的碰撞，以及射线和索引统计。
- Walk 适合静态场景漫游。运动平台不会自动带动观察者，运动物体也不会主动推开观察者。相机视图下的操作会改变相机数据，建议先用普通视图熟悉操作。

## English quick start

[Download the installable ZIP](https://github.com/dawaiwai233/blender_gizmo_navigator/raw/refs/heads/main/GizmoNavigator-1.37.0.zip) for Blender 4.5 or later. Open **Edit → Preferences → Get Extensions → Install from Disk** and select the ZIP.

Right-drag the navigation axes to look around, the magnifier to adjust the lens, or the hand to move. Release to confirm or press `Esc` to cancel. Camera view edits the camera directly.

- **Rotate** — `Alt + RMB`, then `WASD` to move. Press `G` to switch between Walk and Fly. Hold `Tab` to roll or press `Z` to level the view.
- **Zoom** — drag with `Shift + Alt + RMB`. Tap `Tab` to switch between Zoom and Dolly Zoom, `T` to cycle targets. Hold Space to compare with the original framing.
- **Pan** — `Shift + Alt + MMB`. Hold Space to pan in the image plane or `Tab` to orbit around a pivot.

## 构建和测试

扩展源码位于 [gizmo_navigator/](gizmo_navigator/)，截图位于 [docs/](docs/)，回归测试位于 [tests/](tests/)。在仓库根目录运行以下命令，需要可用的 Blender 和 Python 3。

```sh
blender --command extension build --source-dir gizmo_navigator --output-filepath GizmoNavigator-1.37.0.zip
blender --command extension validate GizmoNavigator-1.37.0.zip
python tests/run.py --blender blender
```

测试脚本会比对安装包和源码，再将安装包解压到临时扩展目录，用出厂配置运行行走、碰撞和索引测试。若 Blender 不在 PATH 中，将最后一个 `blender` 替换为可执行文件路径。

另可运行 `python tests/run.py --blender blender --ui` 测试右键菜单、拖动导航和相机焦距。此测试会打开独立的 Blender 窗口并模拟输入，请等待窗口自行关闭。

## 许可证

[GNU GPL v3.0 或更高版本](LICENSE) · `GPL-3.0-or-later`
