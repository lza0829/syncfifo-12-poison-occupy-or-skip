# 纹深（syncfifo）

同步队列器件观测台：波形仿真通过 ∧ 综合无锁存器 ∧ 读写对拍与满空灯位一致 ∧ 写侧毒丸纪律两档对齐且完全相反。

## 目录

- `rtl/` 器件与参数头（存储体、指针、灯位、顶层；`poison_guard`/`poison_fifo` 为写侧完整性仪器）
- `tb/` 主激励 + 水位刻度激励 + 毒丸两档激励（`tb_poison_level.v`）
- `scripts/` 仿真 / 综合 / 刻度 / 毒丸脚本
- `harness/` 合取门禁、日志解析与毒丸参考引擎（`poison_engine.py` / `poison_check.py`）
- `backend/` 控制面（只回摘要字段）
- `frontend/` 中文观测页
- `data/fixtures/` 水位真值、用例名与毒丸节拍真值（`poison_trajectory.txt`）
- `data/runs/` 运行日志（挂载卷）

## 起栈

```bash
docker compose up -d --build
```

- 观测页 http://127.0.0.1:9800
- 控制面 http://127.0.0.1:14800/api/health

## 导航

器件一览 · 波形节选 · 读写对拍 · 满空灯位 · 水位刻度 · 综合体检 · 毒丸纪律 · 合取总评 · 对照说明

## 毒丸纪律（写侧完整性处置）

入队口每拍带一个完整性标志 `bad`。坏字节的处置是**可翻面**的两种互斥纪律，
同一编译产物上用 plusarg 切换：

- `poison_occupy`（占位毒丸，缺省，`pol=0`）：坏字节换成固定毒丸 `0xEE` 入队，
  占一个深度、水位 +1；对拍须见毒丸。
- `poison_skip`（跳槽不占，`pol=1`）：坏字节直接丢弃、不入队，水位 +0；
  对拍既不得见毒丸、也不得见原始坏字节 `0xBD`，只记一次跳槽计数。

同一坏字节夹具上两档完全相反；`sc6` 逐拍翻面再灌同一坏字，毒丸有无与水位 ±1
一起对调。乙队（纯干净账）不得被甲队毒丸污染。scoreboard / 水位尺 / 灯位 / 总评
必须一致，矛盾即判否。

```bash
bash scripts/run_poison.sh both        # 两档各跑一遍并逐拍对账（POISON_CHECK_PASS）
bash scripts/run_poison.sh active      # 按 harness/policies/active 跑并复核
bash scripts/run_poison.sh occupy|skip # 单档
```

翻面持久化在 `harness/policies/active`（页面「毒丸纪律」的翻面按钮写该文件），
亦可 `POL_POLICY=poison_skip` 临时覆盖。

