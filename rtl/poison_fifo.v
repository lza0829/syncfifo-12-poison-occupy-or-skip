// poison_fifo.v —— 带写侧完整性处置的同步队列（本题核心仪器）。
//
// 结构：
//   * 内层 u_body 是原封不动的 sync_fifo（存储体 + 指针 + 灯位）。
//     它只接收 poison_guard 整形过的入队口（enq / enq_data）：
//       - 干净字：原样入队；
//       - 占位档的坏字：换成毒丸 POISON_BYTE 入队，占一深度、水位 +1；
//       - 跳档的坏字：不入队、水位不加。
//     所以内层的水位/灯位天然等于“所选纪律”的水位结论。
//   * u_guard 是 poison_guard：两档处置 + 同沿可观测点（poison_edge / skip_edge
//     / skip_count），波形上坏字沿与跳槽计数可分开看。
//
// 本模块全部时序逻辑只在 poison_guard / 内层 sync_fifo 内且均为同步 DFF；
// 入队整形为纯组合，灯位为纯组合比较，综合不会产生锁存器。
`ifndef POISON_FIFO_V
`define POISON_FIFO_V
`include "fifo_params.vh"

module poison_fifo #(
    parameter integer DATA_W   = `FIFO_DATA_W,
    parameter integer DEPTH    = `FIFO_DEPTH,
    parameter integer ADDR_W   = `FIFO_ADDR_W,
    parameter integer AF_LEVEL = `FIFO_AF_LEVEL,
    parameter integer AE_LEVEL = `FIFO_AE_LEVEL,
    parameter [DATA_W-1:0] POISON_BYTE = 8'hEE
) (
    input  wire                 clk,
    input  wire                 rst_n,
    // 写口（带完整性标志）
    input  wire                 wr_en,
    input  wire                 bad,        // 该笔写携带完整性失败（坏字节）
    input  wire [DATA_W-1:0]    wr_data,
    // 读口
    input  wire                 rd_en,
    output wire [DATA_W-1:0]    rd_data,
    // 处置纪律翻面：0=占位毒丸(缺省) 1=跳槽不占
    input  wire                 pol_sel,
    // 水位与灯位（= 所选纪律下的内层水位，不另设账）
    output wire [ADDR_W:0]      level,
    output wire                 full,
    output wire                 empty,
    output wire                 almost_full,
    output wire                 almost_empty,
    // 同沿可观测点
    output wire                 poison_edge,
    output wire                 skip_edge,
    output wire [ADDR_W:0]      skip_count,
    output wire                 poisoned,
    output wire                 skipped
);
    wire              enq;
    wire [DATA_W-1:0] enq_data;

    poison_guard #(
        .DATA_W  (DATA_W),
        .ADDR_W  (ADDR_W),
        .POISON_BYTE(POISON_BYTE)
    ) u_guard (
        .clk       (clk),
        .rst_n     (rst_n),
        .pol_sel   (pol_sel),
        .wr_en     (wr_en),
        .bad       (bad),
        .wr_data   (wr_data),
        .full      (full),
        .enq       (enq),
        .enq_data  (enq_data),
        .poison_edge(poison_edge),
        .skip_edge (skip_edge),
        .skip_count(skip_count),
        .poisoned  (poisoned),
        .skipped   (skipped)
    );

    sync_fifo #(
        .DATA_W  (DATA_W),
        .DEPTH   (DEPTH),
        .ADDR_W  (ADDR_W),
        .AF_LEVEL(AF_LEVEL),
        .AE_LEVEL(AE_LEVEL)
    ) u_body (
        .clk          (clk),
        .rst_n        (rst_n),
        .wr_en        (enq),
        .wr_data      (enq_data),
        .rd_en        (rd_en),
        .rd_data      (rd_data),
        .full         (full),
        .empty        (empty),
        .almost_full  (almost_full),
        .almost_empty (almost_empty),
        .level        (level)
    );
endmodule
`endif
