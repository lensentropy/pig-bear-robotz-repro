# Rev C 设计核算与布局复核（2026-12-29）

> 本文件以本次上传的 `pig-bear-robotz-repro-main.zip` 中的原生 PCB、BOM、PNP 和 Gerber 快照为准。计算用于识别裕量与风险，不代替实际波形、温升、浪涌及EMC测试。

## 1. 紫板 LM2596 输入电容纹波

每路 `C1/C2`：KNSCHA `KNM2100UF35V149EC0055`，100µF/35V，ESR 80mΩ@100kHz，额定纹波电流 1.516A@100kHz。制造商频率系数在 100–500kHz 为 1.00，因此 150kHz 下不额外降低频率系数。制造商同时建议工作电压低于额定值的 80%，35V电容对应建议工作电压不超过28V。

理想 Buck 输入电容 RMS 纹波估算：

\[
D\approx\frac{V_{OUT}}{V_{IN}},\qquad I_{CIN,rms}\approx I_{OUT}\sqrt{D(1-D)}
\]

| 条件 | D | 输入电容 RMS 纹波 | 相对 1.516A 额定值的余量 |
|---|---:|---:|---:|
| Vin=12V, Vout=5V, Iout=3A | 0.4167 | 1.479A | 2.4% |
| Vin=10V, Vout=5V, Iout=3A | 0.5000 | 1.500A | 1.1% |

这是理想估算，未计电容容差、温度、寿命、布局寄生、实际波形和两路同时工作造成的热耦合。每路目前只有一颗100µF输入电容，额定纹波余量过小。建议在确认输入电压范围和每路最大输出电流后，采用更高纹波额定电容或并联输入电容，并在最终布局中紧贴LM2596的VIN/GND。

`SMBJ15A` 的钳位值目录约24.4V@24.59A，低于35V电容的28V可靠性建议值，但浪涌瞬态过冲可能高于TVS标称钳位值；输入持续电压还必须低于SMBJ15A的15V反向工作电压并留有裕量。

## 2. 紫板 AGA1040330MTB 电感铜损

制造商/目录资料给出：33µH、DCR约90mΩ、Irms 5.5A、Isat 5.7A。早期文档中出现的78mΩ不正确，应以90mΩ为当前核算值。

在 Vin=12V、Vout=5V、Iout=3A、L=33µH、fs=150kHz 条件下：

\[
D\approx 5/12=0.4167
\]

\[
\Delta I_{L,pp}\approx\frac{(V_{IN}-V_{OUT})D}{Lf_s}\approx0.589A
\]

\[
I_{L,rms}\approx\sqrt{I_{OUT}^2+\frac{\Delta I_{L,pp}^2}{12}}\approx3.005A
\]

\[
P_{Cu}\approx I_{L,rms}^2\times DCR\approx0.813W
\]

因此3A直流近似铜损为0.81W/只；0.702W与3A、90mΩ不相符。该计算仍未包含DCR随温度升高、磁芯损耗、邻近效应、实际电感纹波和PCB热阻。若绕组温度显著升高，铜电阻和铜损也会随之增加；Irms/Isat额定值本身不能替代板上温升测试。

## 3. 绿板 C_VLOAD、TVS 与续流二极管

- `C_VLOAD`：JIERR `MA63V100M10X10`，100µF/63V，ESR约30mΩ，目录纹波额定3.1A@100kHz。当前未取得足够的制造商频率修正/寿命曲线，不能直接假定150kHz额定值不变。
- `D_TVS`：SMBJ24A，目录钳位约38.9V@15.4A。
- `D_F1..4`：SS54，VRRM 40V。若VLOAD母线受到TVS钳位，续流二极管在MOSFET导通状态下可能承受接近母线钳位值的反向电压；38.9V与40V之间仅1.1V名义差值，必须结合实际脉冲电流、寄生过冲和器件容差验证。
- `Q1..4` BOM为Tokmas `IRLZ44NPBF`（C5292074）。Infineon原厂同名IRLZ44NPbF资料中的55V耐压、RDS(on)等数据只能作为参考，不能未经来源/批次核验直接视为当前Tokmas物料的保证值。
- `F_VLOAD` 是VLOAD总输入保险丝，不是逐路保护。BOM供应商为Xucheng Elec，C55863132商品条目未完整列出电气曲线；同MPN在Hongda目录存在5A/32V/50A数据，但实际制造商不同，PCBA前应确认实物来源与对应数据手册。

## 4. 蓝板 MQ-2 ADC RC 滤波

`R_MQ2_1=300kΩ`、`R_MQ2_2=200kΩ`，ADC节点的理想戴维南电阻：

\[
R_{th}=300k\parallel200k=120k\Omega
\]

当前 `C_MQ1` 与 `C_MQ2` 都是100nF并联在 `MQ2_ADC`-GND，因此总标称电容为200nF：

\[
\tau=R_{th}C=120k\Omega\times200nF=24ms
\]

\[
5\tau\approx120ms
\]

早期文档按单颗100nF得到12ms/60ms，未计入第二颗并联电容，属于过时计算。实际建立时间还取决于MQ-2模块输出阻抗、ADC采样电容、采样周期、保护器件漏电和电容容差；需要结合固件采样时序验证。

## 5. 蓝板 5V 降压链能力边界

蓝板 `U1=LM2596S-5.0`，但 `L1` 仍是 `XRNR8040-33uH/M`（C5339769），目录额定电流约1.8A、饱和电流约2.05A。芯片的3A输出能力不等于整板3A连续输出能力。必须先列出ESP32、MQ-2加热器、LCD、MCU/传感器以及J_ACT外设的5V负载预算。若系统确实要求接近3A连续输出，可评估同为33µH的XR1050-330M（目录额定4A、Isat 6A、DCR 60mΩ、封装11.5×10.1mm）作为候选，但它不是当前8×8mm器件的直接替换：需要修改封装、布局、铜箔/热设计并重新导出Gerber；未完成这些工作前不能视为已选定替代料。

## 6. PCB 布局距离复核

以下为当前PCB源文件中的器件中心距，单位mm；它们只是布局筛查指标，不是铜箔回路长度。

### 蓝板 LM2596 区

| 器件中心距 | 距离 |
|---|---:|
| C1–U1 | 19.7mm |
| C2–U1 | 14.0mm |
| D1–U1 | 16.5mm |
| L1–U1 | 23.6mm |
| C3–U1 | 16.5mm |

### 紫板双路 LM2596 区

| 器件中心距 | 距离 |
|---|---:|
| C1–U1 / C2–U2 | 13.1mm / 28.8mm |
| C3–U1 / C4–U2 | 12.1mm / 30.0mm |
| D1–U1 / D2–U2 | 14.5mm / 20.3mm |
| L1–U1 / L2–U2 | 26.5mm / 19.6mm |
| C5–U1 / C6–U2 | 17.1mm / 17.9mm |

通道B输入旁路与控制器的中心距尤其大，应重新布局缩短VIN开关电流回路、续流二极管回路和SW节点连接。

### 绿板 TC4427 栅极驱动

当前GATE_DRV1..4在8mil线上、到栅极串联电阻前的总布线长度约45.8mm、39.1mm、34.0mm、26.0mm；驱动器与MOSFET中心距约25–46mm。建议将驱动器和旁路电容靠近MOSFET，缩短栅极与回流环路，并用示波器实测VGS/VDS振铃和开关损耗。

## 7. 连接器与系统级兼容性

- 蓝板J1 XT60与J2 DC座直接并联到VIN_RAW；紫板J_IN XT60与J_DC同样直接并联；绿板J_DC与J_TERM直接并联到5V。每组接口都是替代供电入口，不应同时连接独立电源。
- 蓝板J_UART1 pin1=5V、pin3=TX、pin4=RX；绿板J_UART1 pin1=3V3、pin3=TX、pin4=RX。不能使用直通排线；需不接VCC并交叉TX/RX，或统一两块板的连接器脚位。
- 蓝板J_ACT1..4和绿板J_OUT1..4均为PWM输出，不能作为对方的输入接口直接互连。绿板是四路单向低边PWM，不是H桥；蓝板固件中位/50%语义与绿板停止/0%语义不兼容。
- 蓝板ESP32-DevKitM-1的5V脚直接接主板5V。模块自身USB口供电可能反灌主板5V轨及LM2596输出；在实现power mux/理想二极管/明确断开跳线前，禁止同时接入模块USB和主板5V。

## 8. 生产放行前必须关闭

1. 明确三块板的输入电压范围、持续/峰值电流、同时满载条件、温度和铜厚。
2. 替换紫板无DC额定且停产的SW_MAIN，并重做F1/开关/线束/连接器保护协调。
3. 重做紫板两路LM2596高di/dt布局并提升输入电容纹波余量。
4. 建立蓝板5V负载预算，确认L1电流能力；增加BOOT1默认下拉；解决ESP32 USB反灌和板间UART/PWM接口冲突。
5. 重做绿板驱动器布局；核实Tokmas MOSFET和Xucheng保险丝的实际数据手册/批次；定义逐路保护与硬件急停/使能。
6. 使用JLCEDA Pro从最终原生工程重新运行DRC/ERC、检查全部warning/skip、目视核查原理图/PCB，并重新导出Gerber/BOM/PNP。
7. 实物打样后执行电源启动、满载纹波、热稳定性、浪涌/反接、保护动作、板间通信和EMC验证。

当前没有实物测试结果，不能将Rev C标记为“已通过硬件安全验证”或“可量产”。

## 9. 参考资料

- AGA1040330MTB电感参数：<https://www.atec-group-market.com/en/product/AGA1040330MTB.html>
- TI LM2596官方数据手册：<https://www.ti.com/lit/ds/symlink/lm2596.pdf>
- KNSCHA 100µF/35V输入电容数据（KNM2100UF35V149EC0055，纹波/频率系数/工作电压建议）：<https://atta.szlcsc.com/upload/public/pdf/source/20220426/5696DDB0B22BE88A3CF8D074D2573DF7.pdf>
- XRNR8040-33uH/M蓝板电感目录参数：<https://www.lcsc.com/product-detail/C5339769.html>
- XR1050-330M候选电感目录参数：<https://www.lcsc.com/product-detail/C48391627.html>
- KCD11-2P-W开关目录信息：<https://www.lcsc.com/product-detail/C5884415.html>
- JIERR MA63V100M10X10输出电容目录信息：<https://www.lcsc.com/product-detail/C54321630.html>
- Infineon原厂IRLZ44NPbF数据手册（仅作为同名原厂器件参考，不代表当前Tokmas供货物料）：<https://www.infineon.com/dgdl/Infineon-IRLZ44NPbF-DataSheet-v01_01-EN.pdf>
- Sensirion SHT3x-DIS数据手册：<https://sensirion.com/media/documents/213E6A3B/63A5A569/Datasheet_SHT3x_DIS.pdf>
- Microchip TC4427/TC4427A数据手册：<https://ww1.microchip.com/downloads/en/DeviceDoc/20001423G.pdf>
