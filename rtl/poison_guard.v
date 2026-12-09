// poison_guard.v —— 写侧完整性检查：坏字节的两条互斥处置纪律。
//
// 背景：入队口每拍带一个完整性标志 `bad`。坏字节到底怎么处置，两档纪律：
//   * poison_occupy（占位毒丸，pol_sel=0，缺省）：坏字节替换成固定可识别毒丸
//     POISON_BYTE 后照常入队，占一个深度、水位 +1；对拍里必须看到毒丸。
//     原始坏字节本身绝不入队。
//   * poison_skip（跳槽不占，pol_sel=1）：坏字节直接丢弃、不入队、水位不加；
//     对拍里既不能出现毒丸、也不能出现原始坏字节本身；只允许看到一次
//     可观测的跳槽计数 skip_count 加一。
//
// 同一坏字节夹具上，两档完全相反：占位档多入队一枚毒丸（深度/水位各 +1），
// 跳档少入队一枚（深度/水位不动），且毒丸有无、跳槽计数有无一起对调。
//
// 本模块只做“入队前整形”：`enq` 与 `enq_data` 是纯组合判决，喂给内层原封
// 不动的 sync_fifo；`poison_edge` / `skip_edge` / `skip_count` 为同沿可观测点，
// 全部是带异步复位的同步 DFF（综合成触发器，不是锁存器）。
`ifndef POISON_GUARD_V
`define POISON_GUARD_V
`include "fifo_params.vh"

module poison_guard #(
    parameter integer DATA_W       = `FIFO_DATA_W,
    parameter integer ADDR_W       = `FIFO_ADDR_W,
    // 固定可识别的占位毒丸字（与坏字、干净字取值域互斥，见 TB 夹具）
    parameter [DATA_W-1:0] POISON_BYTE = 8'hEE
) (
    input  wire                 clk,
    input  wire                 rst_n,
    // 权威翻面：0 = 占位毒丸 poison_occupy（缺省）；1 = 跳槽不占 poison_skip
    input  wire                 pol_sel,
    // 写口
    input  wire                 wr_en,
    input  wire                 bad,        // 该笔写携带完整性失败（坏字节）
    input  wire [DATA_W-1:0]    wr_data,
    // 内层队列状态
    input  wire                 full,
    // 整形后的入队口（喂内层 sync_fifo 的 wr_en / wr_data）
    output wire                 enq,
    output wire [DATA_W-1:0]    enq_data,
    // 同沿可观测点：占位毒丸沿 / 跳槽丢弃沿 / 跳槽累计计数
    output reg                  poison_edge,
    output reg                  skip_edge,
    output reg  [ADDR_W:0]      skip_count,
    // 判决旁路（页面/波形便于逐拍核对，纯组合）
    output wire                 poisoned,    // 本拍确实是“坏字节被换毒丸入队”
    output wire                 skipped      // 本拍确实是“坏字节被丢弃”
);
    localparam [ADDR_W:0] ONE = {{ADDR_W{1'b0}}, 1'b1};

    // 只有“队列没满且确有写”的写才被接受。满写是空操作，不计入两档处置。
    wire accept = wr_en & ~full;

    // occupy 档：坏字仍入队（配毒丸数据）；skip 档：坏字强制不入队。
    assign enq      = accept & (bad ? ~pol_sel : 1'b1);
    assign enq_data = (accept & bad & ~pol_sel) ? POISON_BYTE : wr_data;
    assign poisoned = accept & bad & ~pol_sel;
    assign skipped  = accept & bad &  pol_sel;

    // 沿标记与跳槽计数：与写口同一沿采样，异步复位清零。
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            poison_edge <= 1'b0;
            skip_edge   <= 1'b0;
            skip_count  <= {(ADDR_W+1){1'b0}};
        end else begin
            poison_edge <= poisoned;   // 占位档坏字这一拍为 1
            skip_edge   <= skipped;    // 跳档坏字这一拍为 1
            if (skipped)
                skip_count <= skip_count + ONE;
        end
    end
endmodule
`endif
