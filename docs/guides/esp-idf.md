# 从嵌入式工程到可验证的 IDF 镜像

先在 Linux x86-64 按[安装指南](sdk-install.md)准备 SDK 和 XPlat wheel。以下命令在仓库根目录运行，使用一个新目录放置项目与工件。注册表和已激活的原生环境都要选择目标声明的相同版本。需要读取第三方 YAML 锁时在 Host 环境安装 PyYAML。

## 新建独立工程

```sh
work=$(mktemp -d)
xplat sdk list
xplat hardware list
xplat target list
xplat doctor --target esp32c3-idf
xplat init "$work/codec" --template esp-idf
(
  cd "$work/codec"
  xplat resolve > plan.json
  xplat configure --target esp32c3-idf
  xplat test --target esp32c3-idf --locked
  xplat inspect --target esp32c3-idf --memory
)
```

默认应用在 C++ 中调用由 C 编译的 Link 编解码器，检查转义字节与回读载荷。看 `build/esp32c3-idf/current/test-result.json` 中模型、ROM 和串口观测。切换到 C6 时使用独立输出目录并运行 `xplat build --target esp32c6-idf`。只有提供正式执行器的目标才使用 test 或 simulate。需要实际网络服务时从[网关清单](../../products/esp-robot-gateway/project.json)选择相应 Provider。

## 已有 ESP-IDF 项目消费 XPlat

现有工程继续持有 app_main、组件装配、外设初始化和链接决策。按下面的命令在空目录中导出并构建一个完整消费者。输出目录必须不存在。用已激活的 IDF 5.5.6 环境，确保 IDF_PATH、CMake、Ninja、交叉工具和 XPLAT_NATIVE_PYTHON 分别指向已核验的 SDK、工具与解释器。

```sh
mkdir "$work/standalone"
cp -r examples/native/esp-family/main examples/native/esp-family/CMakeLists.txt "$work/standalone/"
xplat idf export --project examples/native/esp-family/project.json \
  --module link.codec --out-dir "$work/standalone/components"
(
  cd "$work/standalone"
  export IDF_COMPONENT_MANAGER=0
  cmake -S . -B build -GNinja -DIDF_TARGET=esp32c3 -DPYTHON="$XPLAT_NATIVE_PYTHON"
  cmake --build build --parallel 4
  riscv32-esp-elf-nm --defined-only build/xplat_consumer.elf | grep xplat_link_encode
)
```

也可直接解开已核对摘要的独立 Component SDK，在普通 IDF 工程以 components 目录使用。CMakeLists.txt 中将 `xp_link_codec` 放入调用方 PRIV_REQUIRES。导出包含已解析的传递依赖与公共契约。每个子目录都具备 CMakeLists.txt 和 idf_component.yml。xplat-components.json 记录文件摘要及许可边界。消费者构建只需官方工具。导出时不能选择应用入口，先单独导入可移植组件，再决定是否迁移整个应用。避免同时加入手拷贝源码和导出组件。修改回到权威源，重新导出和比对清单。

## 在 XPlat 工程选用外部 IDF 组件

在已激活的 SDK 环境中进行一次联网准备。外部包内可能有 CMake 代码，准备前应核对来源及使用权。例子使用官方注册中心的 espressif/qrcode 0.2.0。代码由上游下载，仓库只保存请求、应用和装配声明。

```sh
cp -r examples/native/managed-qr "$work/enroll"
xplat idf prepare --manifest "$work/enroll/idf_component.yml" \
  --target esp32c3 --out-dir "$work/enroll/deps"
xplat configure --project "$work/enroll/project.json" --out-dir "$work/qr"
xplat test --project "$work/enroll/project.json" --out-dir "$work/qr" --locked
```

观测到 `XPLAT PASS enrollment QR width=25` 才计为该输入的模型证据。离线转移需保存整个工程和 deps，包含隐藏文件及原生锁。注册中心内容按组件及相对路径核验。变更清单、删许可或改变下载文件都会阻止复用。升级时在新目录重新求解，检查版本差异、许可与依赖边，然后生成新锁。若 IDF 切换目标或 SDK 修订，重新执行准备。当前适用范围为带注册中心校验清单、许可文件和 2.0.0 原生锁的服务来源。请求清单的 dependencies 可以使用版本字符串或含 version、public、registry_url、require 的服务依赖对象。组件名称按声明顺序保留，依赖对象按官方字段顺序核对。根描述可带 version、targets、maintainers、description、license、tags、url、repository、documentation、issues 和 discussion。当前不支持 git、本地路径替换、overrides 及条件下载规则。局部开发组件可直接用 XPlat 公共模块声明。

两级依赖可按相同步骤将 managed-qr 换为 [managed-touch](../../examples/native/managed-touch/)。FT5x06 驱动依赖 esp_lcd_touch，应用在 QEMU 中断言无效控制器句柄返回 ESP_ERR_INVALID_ARG，不会触发实际 I²C 传输。

## 复核多目标网关

使用一个干净检出，在已激活的 IDF 5.5.6 环境运行以下命令。工作目录须是全新路径，每次独立复建均使用独立检出、工程和输出目录。

```sh
python3 engineering/quality/check_esp_hardware.py --idf "$IDF_PATH"
python3 engineering/release/esp_matrix.py --project gateway --out "$work/gateway"
```

matrix.json 记录 Linux 和九个交叉编译目标的构建身份、失败与资源明细。shared.json 在全部通过后才生成，逐项核对源摘要、翻译单元、MAP 与 ELF 地址、适用的执行回执。首轮失败时保留日志。确认外部条件已恢复且源码未变才可使用 --resume，已有成功项会重新核验。板级信息见[硬件指南](esp-hardware.md)，工作站操作和 IDE 配置见[工作站指南](esp-station.md)。

## 从 v0.5 迁移

1. 保留原始提交、工具和回执用于历史复建。安装同版本 Host 与 Platform Bundle，使用新的输出根目录。
2. 旧的 esp32s3-idf 沿用 5.4.2 和 contract-v1。需要实际 N8R8 板级约束时显式改选 esp32s3-idf55，重新核查容量、引脚和控制台。在 Zephyr 工程中按 native-owned 识别启动与调度所有者。
3. 为组件补齐头文件和依赖。C 与 C++ 间通过公共头声明语言链接。将仅本组件使用的 SDK 库放入 priv_requires，删除对原先所有源集中在 main 的隐含依赖。
4. 将板固定值与产品默认值分离。为自定义布局登记 CSV，不在构建目录临时编辑 sdkconfig。升级镜像采用显式槽位、回滚和确认流程。
5. 重新 resolve、configure、build 和 test。核对[工件规范](../specifications/native-sdk.md)中的锁和测量，重新执行产品级封包及独立验收。旧回执只保留原有资格。

## 内部交付与复验

常规 software_release.py 继续限定八目标和 Robot Lab。新九目标、Linux 网关、六镜像产品、Component SDK 与第三方依赖锁由以下独立补充步骤核验。两个矩阵目录分别运行上一节的完整 gateway 批次。GATEWAY_SHA256 必须来自独立核对过的产品输出。二维码与触控目录来自各自的 idf prepare。核验和生成时均使用同一干净候选源码。

```sh
python3 engineering/release/esp_delivery.py --revision "$REVISION" \
  --first "$COLD_A" --second "$COLD_B" --gateway "$GATEWAY_ZIP" --sha256 "$GATEWAY_SHA256" \
  --qr "$QR_DEPS" --touch "$TOUCH_DEPS" --out "$NATIVE_ASSETS"
python3 engineering/release/esp_delivery.py --revision "$REVISION" \
  --verify "$NATIVE_ASSETS" --sha256 "$APPROVED_SUMS_DIGEST"
```

第一条命令输出 SHA256SUMS 本身的摘要。第二条命令需要从可信记录独立取得这个值，重新推导 SPDX、检查实际成员和固件明细。证明包中的 attempt 标识随独立运行变化，矩阵中的全部载荷、编译身份和模型观测逐项比较。准备归档只含上游元数据、锁和许可。离线重建仍需已核对内容的原始缓存。材料仅供内部技术验收。
