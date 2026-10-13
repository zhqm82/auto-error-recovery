# 常见错误模式与修复方案参考

本文档收录高频错误模式及经过验证的修复方案，供自动修复时参考。知识库（knowledge_base.json）会积累更多个性化经验。

## 1. 权限类错误

**特征**: Permission denied, Access denied, EPERM, EACCES, 权限不足

**修复方案**:
- Windows: 检查文件是否被其他程序占用（如 Excel 打开中）；关闭占用程序后重试
- 输出路径改为用户目录（如 `~/output/`）而非系统目录
- 需要管理员权限时，告知用户手动以管理员身份运行
- 检查文件是否设为只读属性

## 2. 文件缺失类错误

**特征**: File not found, No such file, ENOENT, 找不到文件

**修复方案**:
- 确认相对路径的基准目录（使用绝对路径避免歧义）
- 检查文件名拼写和大小写（Linux/macOS 区分大小写）
- 必要时先创建父目录：`os.makedirs(dirpath, exist_ok=True)`
- 网络文件先确认下载完成再操作

## 3. 命令/工具缺失

**特征**: command not found, 不是内部或外部命令, is not recognized

**修复方案**:
- 使用完整路径调用（如 `C:\Python311\python.exe`）
- 检查 PATH 环境变量
- 告知用户需要安装的工具及安装方式
- Python 包缺失时用 `pip install <package>` 自动安装

## 4. Python 运行时错误

### ModuleNotFoundError / ImportError
- 自动运行 `pip install <模块名>`
- 检查是否在正确的虚拟环境中
- 注意模块名与包名可能不同（如 `import PIL` 对应 `pip install Pillow`）

### SyntaxError / IndentationError
- 检查报错行及前一行：括号、引号、冒号、缩进
- Python 缩进必须统一（空格或 Tab，不可混用）
- f-string 中嵌套引号需注意转义

### KeyError
- 使用 `dict.get(key, default)` 替代直接索引
- 打印字典实际键名确认拼写

### TypeError
- 检查变量类型：`print(type(var))`
- 字符串拼接前用 `str()` 转换

### UnicodeEncodeError / UnicodeDecodeError
- 文件读写显式指定 `encoding='utf-8'`
- Windows 控制台设置 `chcp 65001` 或环境变量 `PYTHONIOENCODING=utf-8`
- 输出到文件而非控制台避免编码问题

## 5. 网络类错误

**特征**: timeout, timed out, connection refused, ConnectionReset

**修复方案**:
- 增加超时时间（如 `timeout=30`）
- 添加重试逻辑：最多 3 次，指数退避（1s, 2s, 4s）
- 检查 URL 是否正确，服务是否启动
- 网络不可达时告知用户，不无限重试

## 6. JSON 解析错误

**特征**: JSONDecodeError, Expecting value, 无效的 JSON

**修复方案**:
- 打印原始响应内容确认是否为 JSON（可能是 HTML 错误页）
- 检查 API 返回的 Content-Type
- 使用 `try/except json.JSONDecodeError` 捕获并记录原始内容
- 大文件用流式解析或 `json.loads` 前先验证

## 7. 磁盘空间不足

**特征**: No space left, disk full, 磁盘已满

**修复方案**:
- 清理临时目录：`%TEMP%`、`/tmp`
- 删除之前生成的中间文件
- 告知用户清理磁盘空间

## 8. 退出码非零

**特征**: exited with code 1/2/..., 返回非零退出码

**修复方案**:
- 必须查看完整 stderr，不能只看退出码
- 逐步拆分命令定位失败环节
- 检查参数顺序和格式
- 对破坏性命令先 dry-run 验证

## 9. 工具调用特定错误

### Bash / 命令执行
- 路径含空格时必须用引号包裹
- PowerShell 与 CMD 语法不同，注意区分
- 管道命令逐步验证每一段

### 文件编辑 (Edit/Write)
- Edit 前必须先 Read 文件
- old_string 必须精确匹配（包括缩进和换行）
- 大文件优先用 Edit 局部修改而非 Write 全量覆盖

## 10. 自动修复决策原则

1. **可逆操作优先自动修复**：安装包、创建目录、修改路径、增加超时
2. **不可逆操作需确认**：删除文件、覆盖数据、修改系统配置
3. **同一错误最多自动重试 3 次**，超过则记录并报告用户
4. **修复后必须验证**：重新执行原操作确认成功
5. **成功修复必须沉淀到知识库**：`knowledge_base.py add`
6. **修复失败必须记录详情**：包括尝试过的方案和失败原因
