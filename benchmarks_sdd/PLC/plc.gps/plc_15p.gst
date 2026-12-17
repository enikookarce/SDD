<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<gxl xmlns="http://www.gupro.de/GXL/gxl-1.0.dtd">
    <graph role="graph" edgeids="false" edgemode="directed" id="plc_15p">
        <attr name="$version"><string>curly</string></attr>
        <node id="sched0"/>
        <node id="r0"/>
        <node id="r1"/>
        <node id="r2"/>
        <node id="r3"/>
        <node id="r4"/>
        <node id="r5"/>
        <node id="r6"/>
        <node id="r7"/>
        <node id="r8"/>
        <node id="r9"/>
        <node id="r10"/>
        <node id="r11"/>
        <node id="p0"/>
        <node id="p1"/>
        <node id="p2"/>
        <node id="p3"/>
        <node id="p4"/>
        <node id="p5"/>
        <node id="p6"/>
        <node id="p7"/>
        <node id="p8"/>
        <node id="p9"/>
        <node id="p10"/>
        <node id="p11"/>
        <node id="p12"/>
        <node id="p13"/>
        <node id="p14"/>
        <edge from="sched0" to="sched0"><attr name="label"><string>Scheduler</string></attr></edge>
        <edge from="r0" to="r0"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r0" to="r0"><attr name="label"><string>Memory</string></attr></edge>
        <edge from="r0" to="r0"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r0"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r1" to="r1"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r1" to="r1"><attr name="label"><string>CPU</string></attr></edge>
        <edge from="r1" to="r1"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r1"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r2" to="r2"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r2" to="r2"><attr name="label"><string>IO</string></attr></edge>
        <edge from="r2" to="r2"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r2"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r3" to="r3"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r3" to="r3"><attr name="label"><string>Memory</string></attr></edge>
        <edge from="r3" to="r3"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r3"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r4" to="r4"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r4" to="r4"><attr name="label"><string>CPU</string></attr></edge>
        <edge from="r4" to="r4"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r4"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r5" to="r5"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r5" to="r5"><attr name="label"><string>IO</string></attr></edge>
        <edge from="r5" to="r5"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r5"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r6" to="r6"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r6" to="r6"><attr name="label"><string>Memory</string></attr></edge>
        <edge from="r6" to="r6"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r6"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r7" to="r7"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r7" to="r7"><attr name="label"><string>CPU</string></attr></edge>
        <edge from="r7" to="r7"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r7"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r8" to="r8"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r8" to="r8"><attr name="label"><string>IO</string></attr></edge>
        <edge from="r8" to="r8"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r8"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r9" to="r9"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r9" to="r9"><attr name="label"><string>Memory</string></attr></edge>
        <edge from="r9" to="r9"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r9"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r10" to="r10"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r10" to="r10"><attr name="label"><string>CPU</string></attr></edge>
        <edge from="r10" to="r10"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r10"><attr name="label"><string>manages</string></attr></edge>
        <edge from="r11" to="r11"><attr name="label"><string>OSRes</string></attr></edge>
        <edge from="r11" to="r11"><attr name="label"><string>IO</string></attr></edge>
        <edge from="r11" to="r11"><attr name="label"><string>free</string></attr></edge>
        <edge from="sched0" to="r11"><attr name="label"><string>manages</string></attr></edge>
        <edge from="p0" to="p0"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p0" to="p0"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p0" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p0" to="r0"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p0" to="r1"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p0" to="r2"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p1" to="p1"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p1" to="p1"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p1" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p1" to="r2"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p1" to="r1"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p1" to="r3"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p2" to="p2"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p2" to="p2"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p2" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p2" to="r2"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p2" to="r3"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p2" to="r4"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p3" to="p3"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p3" to="p3"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p3" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p3" to="r6"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p3" to="r5"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p3" to="r7"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p4" to="p4"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p4" to="p4"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p4" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p4" to="r6"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p4" to="r7"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p4" to="r8"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p5" to="p5"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p5" to="p5"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p5" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p5" to="r8"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p5" to="r7"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p5" to="r9"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p6" to="p6"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p6" to="p6"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p6" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p6" to="r10"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p6" to="r11"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p6" to="r0"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p7" to="p7"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p7" to="p7"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p7" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p7" to="r0"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p7" to="r11"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p7" to="r1"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p8" to="p8"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p8" to="p8"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p8" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p8" to="r0"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p8" to="r1"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p8" to="r2"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p9" to="p9"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p9" to="p9"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p9" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p9" to="r4"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p9" to="r3"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p9" to="r5"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p10" to="p10"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p10" to="p10"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p10" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p10" to="r4"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p10" to="r5"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p10" to="r6"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p11" to="p11"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p11" to="p11"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p11" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p11" to="r6"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p11" to="r5"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p11" to="r7"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p12" to="p12"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p12" to="p12"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p12" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p12" to="r8"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p12" to="r9"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p12" to="r10"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p13" to="p13"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p13" to="p13"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p13" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p13" to="r10"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p13" to="r9"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p13" to="r11"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p14" to="p14"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p14" to="p14"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p14" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p14" to="r10"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p14" to="r11"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p14" to="r0"><attr name="label"><string>need3</string></attr></edge>
    </graph>
</gxl>
