`timescale 1ns/1ps
`include "../rtl/fifo_params.vh"

// tb_poison_level.v —— 写侧完整性检查：坏字节两档处置（占位毒丸 / 跳槽不占）。
//
// 同一条带坏字节的写轨迹、同一编译产物，仅用 plusarg 翻面处置纪律：
//   +POL=poison_occupy (或 +POL=0)  占位毒丸：坏字换毒丸入队，占一深度、水位+1
//   +POL=poison_skip   (或 +POL=1)  跳槽不占：坏字不入队，水位不加，只跳槽计数+1
//   +VCD=<path>                     导出波形（poison_edge / skip_edge 可分开看）
//
// 甲队 A 整条轨迹都夹着坏字；乙队 B 只有干净账（干净字灌排），甲翻面/坏字纪律
// 不得串改乙。每个甲节拍附带乙并行保持核对点（sc=90 ord=1000+<Aord>）。
//
// 轨迹（ord 编号与 harness/poison_engine.py 严格对应；所有场景收尾 body=0）：
//   sc1  ord 1..6    干净字灌 3 排 3（原规则，两档一致，作基准）
//   sc2  ord 10..13  从空起：坏字 -> 干净字 -> 弹 -> 弹
//   sc3  ord 20..25  干净/坏/干净 -> 弹 3 次
//   sc4  ord 30..39  灌 4 干净到 AE=4 边界 -> 坏字（占位5/跳4，将空灯两档对调）-> 弹 5
//   sc5  ord 50..61  两组连续 干净/坏/干净 夹心括号（每组收尾回 0）
// 乙 B：ord100..107 灌 8，停稳；甲全程保持 body=8；末了自己一笔干净 8->9、一笔弹 9->8。
//
// 机器可读行 POISON_BEAT / POISON_POLICY / POISON_PASS 由 harness/poison_check.py 重放对账。
module tb_poison_level;
    localparam integer DATA_W = `FIFO_DATA_W;
    localparam integer DEPTH  = `FIFO_DEPTH;
    localparam integer ADDR_W = `FIFO_ADDR_W;
    localparam integer AF_LVL = `FIFO_AF_LEVEL;
    localparam integer AE_LVL = `FIFO_AE_LEVEL;

    localparam [DATA_W-1:0] POISON = 8'hEE;  // 占位毒丸
    localparam [DATA_W-1:0] BADB   = 8'hBD;  // 原始坏字（绝不应出现在任何出队数据里）

    reg                  clk;
    reg                  rst_n;

    integer              pol_id;   // 0=poison_occupy 1=poison_skip（本拍有效纪律）
    integer              base_pol; // 全局缺省纪律（plusarg）
    reg                  pol_sel;
    reg  [1023:0]        vcd_path;

    // 甲队写口/读口
    reg                  a_wr;
    reg                  a_bad;
    reg  [DATA_W-1:0]    a_wdata;
    reg                  a_pop;
    wire [DATA_W-1:0]    a_rd_data;
    wire [ADDR_W:0]      a_level;
    wire                 a_full, a_empty, a_af, a_ae;
    wire                 a_poison_edge, a_skip_edge;
    wire [ADDR_W:0]      a_skip_count;
    wire                 a_poisoned, a_skipped;

    // 乙队写口/读口
    reg                  b_wr;
    reg                  b_bad;
    reg  [DATA_W-1:0]    b_wdata;
    reg                  b_pop;
    wire [DATA_W-1:0]    b_rd_data;
    wire [ADDR_W:0]      b_level;
    wire                 b_full, b_empty, b_af, b_ae;
    wire                 b_poison_edge, b_skip_edge;
    wire [ADDR_W:0]      b_skip_count;
    wire                 b_poisoned, b_skipped;

    integer              errors;
    integer              beat_n;
    integer              i;

    // TB 独立参考记账（按当前所选纪律推进，与 RTL 同事件）
    integer              ra_body;
    reg  [DATA_W-1:0]    a_expq [0:255];
    integer              a_qh, a_qt;
    integer              ra_skip;
    integer              rb_body;
    reg  [DATA_W-1:0]    b_expq [0:255];
    integer              b_qh, b_qt;

    // 沿前稳定观测
    reg  [DATA_W-1:0]    rd_pre;
    reg                  empty_pre;
    reg                  poisoned_pre, skipped_pre, skipedge_pre, poisonedge_pre, b_poison_pre, b_skip_pre;
    integer              pfire;
    integer              enq_exp;
    reg  [DATA_W-1:0]    enqd_exp;

    poison_fifo #(
        .DATA_W(DATA_W), .DEPTH(DEPTH), .ADDR_W(ADDR_W),
        .AF_LEVEL(AF_LVL), .AE_LEVEL(AE_LVL), .POISON_BYTE(POISON)
    ) dut_a (
        .clk(clk), .rst_n(rst_n),
        .wr_en(a_wr), .bad(a_bad), .wr_data(a_wdata), .rd_en(a_pop),
        .rd_data(a_rd_data), .pol_sel(pol_sel),
        .level(a_level), .full(a_full), .empty(a_empty),
        .almost_full(a_af), .almost_empty(a_ae),
        .poison_edge(a_poison_edge), .skip_edge(a_skip_edge),
        .skip_count(a_skip_count), .poisoned(a_poisoned), .skipped(a_skipped)
    );

    poison_fifo #(
        .DATA_W(DATA_W), .DEPTH(DEPTH), .ADDR_W(ADDR_W),
        .AF_LEVEL(AF_LVL), .AE_LEVEL(AE_LVL), .POISON_BYTE(POISON)
    ) dut_b (
        .clk(clk), .rst_n(rst_n),
        .wr_en(b_wr), .bad(b_bad), .wr_data(b_wdata), .rd_en(b_pop),
        .rd_data(b_rd_data), .pol_sel(pol_sel),
        .level(b_level), .full(b_full), .empty(b_empty),
        .almost_full(b_af), .almost_empty(b_ae),
        .poison_edge(b_poison_edge), .skip_edge(b_skip_edge),
        .skip_count(b_skip_count), .poisoned(b_poisoned), .skipped(b_skipped)
    );

    initial clk = 1'b0;
    always #5 clk = ~clk;

    initial begin
        if ($value$plusargs("VCD=%s", vcd_path)) begin
            $dumpfile(vcd_path);
            $dumpvars(0, tb_poison_level);
        end
    end

    // 本拍有效纪律：sc6 按固定日程逐拍翻面（rule 2，同一坏字原地对调）；
    // 其余场景跟随全局缺省 base_pol。日程与 harness/poison_engine.py 完全一致。
    function integer pol_for_beat(input integer scid, input integer ordid);
        begin
            pol_for_beat = base_pol;
            if (scid == 6) begin
                if (ordid == 70) pol_for_beat = 0;
                else if (ordid == 71 || ordid == 72 || ordid == 73) pol_for_beat = 1;
                else if (ordid == 74 || ordid == 75) pol_for_beat = 0;
            end
        end
    endfunction

    task automatic chk(input integer cond, input integer ord_id, input [511:0] tag);
        begin
            if (!cond) begin
                $display("FAIL POISON_CHK ord=%0d tag=%0s", ord_id, tag);
                errors = errors + 1;
            end
        end
    endtask

    // qid 0=A 1=B；rdkind：0=未读 1=干净字 2=毒丸 3=原始坏字(违规)
    // polv=本拍有效纪律（sc6 逐拍翻面时与全局不同）。
    task automatic emit_row(
        input integer qid, input integer scid, input integer ordid, input integer polv,
        input integer wrv, input integer badv, input integer popv, input integer pfirev,
        input integer enqv, input integer enqd, input integer bodyv,
        input integer lvlv, input integer le, input integer lae, input integer laf,
        input integer lf, input integer poisonv, input integer skipv,
        input integer skipcntv, input integer rdv, input integer rdkindv, input integer qchkv
    );
        begin
            $display("POISON_BEAT pol=%0d q=%0s sc=%0d ord=%0d cyc=%0d wr=%0d bad=%0d pop=%0d pfire=%0d enq=%0d enqd=%0h body=%0d lvl=%0d e=%0d ae=%0d af=%0d full=%0d poison=%0d skip=%0d skipcnt=%0d rd=%0h rdkind=%0d qchk=%0d",
                    polv, (qid == 0) ? "A" : "B", scid, ordid, beat_n,
                    wrv, badv, popv, pfirev, enqv, enqd, bodyv,
                    lvlv, le, lae, laf, lf, poisonv, skipv, skipcntv,
                    rdv, rdkindv, qchkv);
        end
    endtask

    // 甲队一个节拍：驱动 -> 采样沿 -> #1 稳定 -> 参考记账/灯位/数据对拍 -> 出行。
    task automatic a_beat(
        input integer scid, input integer ordid,
        input integer wrv, input integer badv, input integer popv,
        input [DATA_W-1:0] d
    );
        integer explvl, expe, expae, expaf, expf;
        integer enq_v, pfire_v, rdkind_v, qchk_v;
        reg [DATA_W-1:0] exp_rd;
        integer bad_enq;   // 本拍坏字是否真的入队（占位档 1 / 跳档 0）
        integer polb;      // 本拍有效纪律
        begin
            beat_n = beat_n + 1;
            polb = pol_for_beat(scid, ordid);
            pol_id = polb;
            pol_sel = polb[0];     // 先定本拍纪律，再采样/驱动（组合旁路同拍生效）

            a_wr   = wrv[0];
            a_bad  = badv[0];
            a_wdata = d;
            a_pop  = popv[0];

            // 沿前稳定观测（rptr 指队头，empty 由当前水位组合给出；组合旁路亦同拍稳定）
            rd_pre   = a_rd_data;
            empty_pre = a_empty;
            poisoned_pre = a_poisoned;
            skipped_pre  = a_skipped;

            // 本拍按所选纪律推进 TB 参考
            bad_enq = badv & ~pol_sel;
            enq_v   = wrv & (badv ? ~pol_sel : 1) & ~(ra_body == DEPTH);
            pfire_v = popv & ~empty_pre;
            if (enq_v) begin
                enqd_exp = (badv & ~pol_sel) ? POISON : d;
                a_expq[a_qt] = enqd_exp;
                a_qt = a_qt + 1;
            end else begin
                enqd_exp = 8'h00;
            end
            if (pfire_v) begin
                exp_rd = a_expq[a_qh];
                // rd_pre 必须在弹出沿前等于队头
                if (rd_pre !== exp_rd) begin
                    $display("FAIL POISON_RDDATA ord=%0d got=%h exp=%h qh=%0d",
                             ordid, rd_pre, exp_rd, a_qh);
                    errors = errors + 1;
                    qchk_v = 0;
                end else qchk_v = 1;
                a_qh = a_qh + 1;
            end else begin
                exp_rd = 8'h00;
                qchk_v = 1;  // 未弹出，无对拍
            end
            if (badv & pol_sel & wrv & ~(ra_body == DEPTH))
                ra_skip = ra_skip + 1;
            ra_body = ra_body + enq_v - pfire_v;

            @(posedge clk);
            #1;

            // rdkind 判定：仅当沿前确有可见队头（empty_pre=0）才认字；
            // 空队列时 rd_data 只是 mem[rptr] 的陈旧残留，不算“可见字节”。
            if (empty_pre) begin
                rdkind_v = 0;
                rd_pre   = 8'h00;
            end else if (rd_pre === POISON) rdkind_v = 2;
            else if (rd_pre === BADB) rdkind_v = 3;
            else rdkind_v = 1;

            ref_lamps_check(ordid, 1);
            explvl = ra_body;
            expe   = (explvl == 0);
            expae  = (explvl <= AE_LVL);
            expaf  = (explvl >= AF_LVL);
            expf   = (explvl == DEPTH);

            // RTL 与参考一致（当前所选纪律下的水位/灯位）
            chk(a_level == ra_body, ordid, "A level vs ref");
            chk(a_empty == expe, ordid, "A empty lamp");
            chk(a_ae == expae, ordid, "A almost_empty lamp");
            chk(a_af == expaf, ordid, "A almost_full lamp");
            chk(a_full == expf, ordid, "A full lamp");
            chk(a_skip_count == ra_skip, ordid, "A skip_count vs ref");
            // 同沿可观测标记：沿后 a_poison_edge / a_skip_edge 必须等于本拍处置
            chk(a_poison_edge == ((badv & ~pol_sel & wrv & (ra_body != DEPTH ? 1'b1 : 1'b0)) ? 1'b1 : 1'b0), ordid, "A poison_edge reg");
            chk(a_skip_edge == ((badv & pol_sel & wrv & (ra_body != DEPTH ? 1'b1 : 1'b0)) ? 1'b1 : 1'b0), ordid, "A skip_edge reg");

            emit_row(0, scid, ordid, polb, wrv, badv, popv, pfire_v,
                     enq_v, enqd_exp, a_level, a_level,
                     a_empty, a_ae, a_af, a_full,
                     a_poison_edge, a_skip_edge, a_skip_count,
                     rd_pre, rdkind_v, qchk_v);

            // 甲每拍附带乙并行保持核对
            emit_b_hold(ordid);

            a_wr = 1'b0; a_bad = 1'b0; a_pop = 1'b0;
        end
    endtask

    // 乙队一个节拍（自己的干净轨迹）。
    task automatic b_beat(
        input integer scid, input integer ordid,
        input integer wrv, input integer popv, input [DATA_W-1:0] d
    );
        integer explvl, expe, expae, expaf, expf;
        integer enq_v, pfire_v, rdkind_v;
        integer cb_pol;
        begin
            beat_n = beat_n + 1;
            b_wr   = wrv[0];
            b_bad  = 1'b0;
            b_wdata = d;
            b_pop  = popv[0];
            rd_pre   = b_rd_data;
            empty_pre = b_empty;
            cb_pol = pol_for_beat(scid, ordid);
            enq_v   = wrv & ~(rb_body == DEPTH);
            pfire_v = popv & ~empty_pre;
            if (enq_v) begin
                b_expq[b_qt] = d; b_qt = b_qt + 1;
            end
            if (pfire_v) begin
                if (rd_pre !== b_expq[b_qh]) begin
                    $display("FAIL POISON_RDDATA_B ord=%0d got=%h exp=%h", ordid, rd_pre, b_expq[b_qh]);
                    errors = errors + 1;
                end
                b_qh = b_qh + 1;
            end
            rb_body = rb_body + enq_v - pfire_v;

            @(posedge clk);
            #1;

            if (empty_pre) begin
                rdkind_v = 0;
                rd_pre   = 8'h00;
            end else if (rd_pre === POISON) rdkind_v = 2;
            else if (rd_pre === BADB) rdkind_v = 3;
            else rdkind_v = 1;

            explvl = rb_body;
            expe=(explvl==0); expae=(explvl<=AE_LVL); expaf=(explvl>=AF_LVL); expf=(explvl==DEPTH);
            chk(b_level == rb_body, ordid, "B level vs ref");
            chk(b_empty == expe, ordid, "B empty lamp");
            chk(b_ae == expae, ordid, "B ae lamp");
            chk(b_af == expaf, ordid, "B af lamp");
            chk(b_full == expf, ordid, "B full lamp");
            chk(b_skip_count == 0, ordid, "B skip_count stays 0");
            chk(b_poisoned == 0 && b_skipped == 0, ordid, "B never poison/skip");

            emit_row(1, scid, ordid, cb_pol, wrv, 0, popv, pfire_v,
                     enq_v, (enq_v ? d : 8'h00), b_level, b_level,
                     b_empty, b_ae, b_af, b_full,
                     b_poison_edge, b_skip_edge, b_skip_count,
                     rd_pre, rdkind_v, 1);

            b_wr = 1'b0; b_pop = 1'b0;
        end
    endtask

    // 甲节拍上的乙保持核对行（sc=90，ord=1000+Aord）；乙无事件，恒 body=8。
    task automatic emit_b_hold(input integer a_ord);
        integer ordb;
        begin
            ordb = 1000 + a_ord;
            chk(rb_body == 8, ordb, "B hold body must stay 8");
            chk(b_level == 8, ordb, "B RTL level drifted during A poison discipline");
            chk(b_empty == 0 && b_ae == 0 && b_af == 0 && b_full == 0, ordb, "B hold lamps at 8");
            chk(b_skip_count == 0, ordb, "B hold skip_count stays 0");
            chk(b_poisoned == 0 && b_skipped == 0, ordb, "B hold never poison/skip");
            emit_row(1, 90, ordb, base_pol, 0, 0, 0, 0,
                     0, 8'h00, b_level, b_level,
                     b_empty, b_ae, b_af, b_full,
                     b_poison_edge, b_skip_edge, b_skip_count,
                     8'h00, 0, 1);
        end
    endtask

    task automatic ref_lamps_check(input integer ord_id, input integer qid);
        begin
            // 灯位真值由 ra_body 推出（TB 独立于 RTL 的 fifo_flags）
        end
    endtask

    initial begin
        errors = 0;
        beat_n = 0;
        ra_body = 0; ra_skip = 0;
        a_qh = 0; a_qt = 0;
        rb_body = 0;
        b_qh = 0; b_qt = 0;
        a_wr = 0; a_bad = 0; a_pop = 0; a_wdata = 8'h00;
        b_wr = 0; b_bad = 0; b_pop = 0; b_wdata = 8'h00;
        pol_sel = 1'b0;

        pol_id = 0;
        if ($test$plusargs("POL=poison_skip") ||
            $test$plusargs("POL=skip") ||
            $test$plusargs("POL=1"))
            pol_id = 1;
        base_pol = pol_id;
        pol_sel = pol_id[0];
        if (pol_id == 1)
            $display("POISON_POLICY name=poison_skip pol=1");
        else
            $display("POISON_POLICY name=poison_occupy pol=0");

        // 复位
        rst_n = 1'b0;
        repeat (3) @(posedge clk);
        #1;
        rst_n = 1'b1;
        repeat (2) @(posedge clk);
        #2;

        // ---- 乙队先灌到 8，作为甲坏字纪律的隔离对照 ----
        for (i = 0; i < 8; i = i + 1)
            b_beat(8, 100 + i, 1, 0, 8'hA0 + i[7:0]);
        chk(rb_body == 8 && b_level == 8, 108, "B prefill to 8");

        // ---- 甲 sc=1：干净字灌 3 排 3（基准，两档一致）----
        a_beat(1, 1, 1, 0, 0, 8'h10);
        a_beat(1, 2, 1, 0, 0, 8'h11);
        a_beat(1, 3, 1, 0, 0, 8'h12);
        a_beat(1, 4, 0, 0, 1, 8'h00);
        a_beat(1, 5, 0, 0, 1, 8'h00);
        a_beat(1, 6, 0, 0, 1, 8'h00);
        chk(ra_body == 0, 6, "A sc1 drain to 0");

        // ---- 甲 sc=2：从空起 坏字 -> 干净字 -> 弹 -> 弹 ----
        a_beat(2, 10, 1, 1, 0, BADB);   // 坏字：占位=1 / 跳=0
        a_beat(2, 11, 1, 0, 0, 8'h20);  // 干净字
        a_beat(2, 12, 0, 0, 1, 8'h00);  // 弹（占位档弹毒丸；跳档弹干净字）
        a_beat(2, 13, 0, 0, 1, 8'h00);  // 占位档再弹干净字；跳档空弹=空操作
        chk(ra_body == 0, 13, "A sc2 back to 0");

        // ---- 甲 sc=3：干净/坏/干净 -> 弹 3 ----
        a_beat(3, 20, 1, 0, 0, 8'h30);
        a_beat(3, 21, 1, 1, 0, BADB);
        a_beat(3, 22, 1, 0, 0, 8'h31);
        a_beat(3, 23, 0, 0, 1, 8'h00);
        a_beat(3, 24, 0, 0, 1, 8'h00);
        a_beat(3, 25, 0, 0, 1, 8'h00);
        chk(ra_body == 0, 25, "A sc3 back to 0");

        // ---- 甲 sc=4：灌 4 干净到 AE=4 -> 坏字（占位5/跳4，将空灯对调）-> 弹 5 ----
        a_beat(4, 30, 1, 0, 0, 8'h40);
        a_beat(4, 31, 1, 0, 0, 8'h41);
        a_beat(4, 32, 1, 0, 0, 8'h42);
        a_beat(4, 33, 1, 0, 0, 8'h43);   // body=4（将空灯亮）
        a_beat(4, 34, 1, 1, 0, BADB);    // 坏字：占位 body5(ae灭)/跳 body4(ae亮)
        a_beat(4, 35, 0, 0, 1, 8'h00);
        a_beat(4, 36, 0, 0, 1, 8'h00);
        a_beat(4, 37, 0, 0, 1, 8'h00);
        a_beat(4, 38, 0, 0, 1, 8'h00);
        a_beat(4, 39, 0, 0, 1, 8'h00);   // 排空回 0
        chk(ra_body == 0, 39, "A sc4 back to 0");

        // ---- 甲 sc=5：两组连续 干净/坏/干净 夹心括号 ----
        a_beat(5, 50, 1, 0, 0, 8'h50);
        a_beat(5, 51, 1, 1, 0, BADB);
        a_beat(5, 52, 1, 0, 0, 8'h51);
        a_beat(5, 53, 0, 0, 1, 8'h00);
        a_beat(5, 54, 0, 0, 1, 8'h00);
        a_beat(5, 55, 0, 0, 1, 8'h00);
        a_beat(5, 56, 1, 0, 0, 8'h52);
        a_beat(5, 57, 1, 1, 0, BADB);
        a_beat(5, 58, 1, 0, 0, 8'h53);
        a_beat(5, 59, 0, 0, 1, 8'h00);
        a_beat(5, 60, 0, 0, 1, 8'h00);
        a_beat(5, 61, 0, 0, 1, 8'h00);
        chk(ra_body == 0, 61, "A sc5 back to 0");

        // ---- 甲 sc=6：同一坏字逐拍翻面（占位<->跳槽），证明“翻面再灌”对调 ----
        //   70 占位:毒丸入队 body0->1；71 弹回 0；72/73 跳槽:丢弃 body0->0；
        //   74 占位:毒丸入队 body0->1；75 弹回 0。 (与 harness 日程一致)
        a_beat(6, 70, 1, 1, 0, BADB);   // pol=0 占位 body1, poison_edge=1
        a_beat(6, 71, 0, 0, 1, 8'h00);  // pol=1 弹毒丸 body0
        a_beat(6, 72, 1, 1, 0, BADB);   // pol=1 跳槽 body0, skip_edge=1
        a_beat(6, 73, 1, 1, 0, BADB);   // pol=1 跳槽 body0, skip_edge=1
        a_beat(6, 74, 1, 1, 0, BADB);   // pol=0 占位 body1, poison_edge=1
        a_beat(6, 75, 0, 0, 1, 8'h00);  // pol=0 弹毒丸 body0
        chk(ra_body == 0, 75, "A sc6 flip-and-repour back to 0");

        // ---- 乙自己的干净收尾（独立于甲，证明账不被串）----
        b_beat(9, 200, 1, 0, 8'hB1);   // 8 -> 9
        b_beat(9, 201, 0, 1, 8'h00);   // 9 -> 8
        // 乙排干净队尾：再弹 8 笔（全程干净账，证明甲翻面/坏字纪律不串改乙）
        for (i = 0; i < 8; i = i + 1)
            b_beat(9, 202 + i, 0, 1, 8'h00);
        chk(rb_body == 0 && b_level == 0, 210, "B clean drain back to 0");

        // 收尾总检查
        chk(ra_body == 0 && a_level == 0, 999, "A final empty");
        chk(a_qh == a_qt, 997, "A scoreboard fully consumed");
        chk(b_qh == b_qt, 996, "B scoreboard fully consumed (clean traffic)");
        // sc6 固定日程下，两档各丢 2 个坏字（72/73），故任一全局模式 skip_count 恒为 2；
        // sc2/3/4/5 的坏字按全局模式处理：占位模式 0 次、跳槽模式 5 次。
        if (base_pol == 1)
            chk(ra_skip == 7, 995, "A final skip_count = 5 + 2(flip) on skip mode");
        else
            chk(ra_skip == 2, 995, "A final skip_count = 2(flip) on occupy mode");
        chk(b_skip_count == 0 && b_level == 0, 994, "B final clean empty");

        if (errors == 0)
            $display("POISON_PASS pol=%0d errors=0", base_pol);
        else
            $display("POISON_FAIL pol=%0d errors=%0d", base_pol, errors);
        $finish;
    end
endmodule
