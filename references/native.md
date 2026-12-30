# 原生接入与回读

按当前会话实际暴露的能力选择一条路径。接口名仅用于定位，调用前检查参数、作用域、返回值及版本。不要为接入某个编辑器改动用户的其他配置。

## 共同约定

| 要解决的事 | 需要读到或创建的原生信息 |
|---|---|
| 锁定目标 | 工作区、工程、板卡、层级实例路径、图页、当前版本、未保存状态。显示名重名时用稳定 ID |
| 放置 | 库器件 ID、符号单元、封装、属性可见性、旋转镜像后的真实脚端、符号和文字包围盒 |
| 接线 | 引脚、导线、明确的分支连接点、网络标签、供电符号、层次端口、原生 NC。区分图形与电气对象 |
| 审核 | 可见几何、原生网表、悬空标志、规则检查、保存后的再次读取。缺失的能力列为未核项 |

新设计先做器件与网络关系表，再写画布。修改先存原网表与稳定对象 ID，只处理目标对象及相关导线。跨模块移动前区分内部线和外部线，整组平移内部对象，外部线在边界重接。不要按矩形范围盲删，图框、邻图标签和相邻支路可能落在同一范围内。删除旧器件后回查遗留的导线、标志、文字、悬空点。

## 嘉立创EDA 专业版

### 存在原理图专用 MCP 工具时

1. 先确认扩展实际在线，通过 `schematic_list_pages` 枚举目标，再用 `schematic_inspect_page` 带 `includeWires=true` 读取图页。大图按 `schematic_inspect_region` 局部确认。用 `schematic_get_page_occupancy` 保留图签，结合 `schematic_find_free_regions` 试排。区分轮廓占地与含间隙的不可放置区。
2. 新建时用 `schematic_design_create` 建逻辑草稿。以 `component_search` 匹配确切的器件和库 ID，经 `schematic_design_add_resolved_components` 锁定。按模块连网，经 `schematic_design_validate` 和 `schematic_design_export` 检查图与脚号。跨会话需保留草稿时用 `schematic_design_save`。
3. 若使用 `schematic_import_design_json`，以 `placement.groupId` 和相对锚点保持外围与主件成组。先 `dryRun=true` 检查分组、分页和未声明脚。保持严格脚号检查，补全漏脚。试排成功依旧需要实放回读。中断先查 `schematic_import_status`，不要重复整批导入。
4. 局部两点用 `schematic_connect_pin_pairs`，比较先横后竖与先竖后横。复杂局部路径用 `schematic_create_wires`。普通线不传 net 字段。需要可见网名时用 `schematic_create_net_labels`，迁移时用 `schematic_update_net_labels` 指定标签 ID。仅电源与地用 `schematic_create_net_flags`，信号端口通过 `schematic_create_ports_for_pins` 从脚向外引出，保留冲突拒绝。
5. 用 `schematic_move_components_with_wires` 时，核对显式传入的整根线 ID。跨区线不能随一侧整体移动。必要时按批准的脚表用 `schematic_set_no_connects`。写后重新读取图页和相邻网络，用 `schematic_analyze_readability` 定位候选问题，用 `schematic_run_drc` 请求严格检查与可用的明细。

### 官方网关可用时

先查 `easyeda_bridge_status`，按实际窗口和项目定位。多窗口时核对目标，避免切错窗口。通过 `easyeda_execute` 仅在已授权目标中执行。不要在有未保存改动的窗口直接切换工程。

- 枚举时可按空间和目录查工程 ID，读取 `eda.dmt_Project.getCurrentProjectInfo()`、`eda.dmt_SelectControl.getCurrentDocumentInfo()` 和 `eda.dmt_Schematic.getAllSchematicPagesInfo()`。当前焦点可能在 PCB，工程正确不等于图页正确。
- 只读快照可用 `eda.sys_FileManager.getProjectFileByProjectUuid` 指定工程 ID 和 epro2 类型。保存在用户允许的本地工作区。不要把完整工程、账号信息或访问凭据写入公开示例。
- 查当前版本的 `sch_PrimitiveComponent`、`sch_PrimitiveWire`、原生网络对象和属性方法。通过 `getAllPinsByPrimitiveId` 回读已放元件，真实脚端优先于符号中心推算。区分网标、图框和有位号的元件。落线、移动、改属性后等写入完成，再取对象确认。
- 在目标原理图上下文，优先用 `eda.sch_ManufactureData.getNetlistFile()` 取原生网表文件并核实格式。根据当前版本选择 `eda.sch_Drc.check` 支持的重载。只有布尔结果或告警数量时，照实记录，不能编造具体错误或声称零告警。
- 专用 MCP 离线时可用官方网关完成受支持的步骤。不要让两个接入端同时写同一页。避免套用面向“全部引脚扇出”的默认排版。

### A4 实施要点

从图框实际属性读取纸张、宽高、比例、标题栏与边界。标题栏符号的 BBOX 可能只包住图签，也可能包住整页，需核对原生几何。不要把页面原点等同于屏幕左上，也不要在编辑器坐标和导出坐标之间直接搬数值。先取两个已知脚端定向，一处现有标题校验大小。

## 其他有 AI 接口的 EDA

- 有专用连接器时，根据工具清单找到上表的等效操作。先以实际读取验证坐标增减方向、角度、连接点语义、图纸比例、网格和标签作用域。工具名、枚举、数值单位不要跨编辑器套用。
- 在具有多层原理图的编辑器（如 KiCad）中，保留工程原有的局部、全局和层次标签语义及各实例路径。分页时核对父图页引脚与子页端口。搬动子页不能让两个实例内的同名局部网意外合并。沿用已有库表、实例标识、符号与封装引用。
- 只有文件通道时，使用目标版本支持的库或序列化器操作副本，保留未知字段、稳定 ID 和图页引用。用目标编辑器重新打开、导出网表并运行原生检查。没有可用原理图写接口时不要用 PCB 操作模拟。
- 支持原生网表而缺少几何导出时，仍可使用通用逐脚表。几何检查由编辑器的对象和空间查询完成。缺少读回或检查能力时，具体指明哪些结果还未验证。
