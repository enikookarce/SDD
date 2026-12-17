<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<gxl xmlns="http://www.gupro.de/GXL/gxl-1.0.dtd">
    <graph role="graph" edgeids="false" edgemode="directed" id="plc_6p">
        <attr name="$version"><string>curly</string></attr>
        <node id="sched0"/>
        <node id="r0"/>
        <node id="r1"/>
        <node id="r2"/>
        <node id="r3"/>
        <node id="r4"/>
        <node id="r5"/>
        <node id="p0"/>
        <node id="p1"/>
        <node id="p2"/>
        <node id="p3"/>
        <node id="p4"/>
        <node id="p5"/>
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
        <edge from="p3" to="r0"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p3" to="r5"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p3" to="r1"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p4" to="p4"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p4" to="p4"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p4" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p4" to="r0"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p4" to="r1"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p4" to="r2"><attr name="label"><string>need3</string></attr></edge>
        <edge from="p5" to="p5"><attr name="label"><string>Process</string></attr></edge>
        <edge from="p5" to="p5"><attr name="label"><string>idle</string></attr></edge>
        <edge from="p5" to="sched0"><attr name="label"><string>scheduledBy</string></attr></edge>
        <edge from="p5" to="r2"><attr name="label"><string>need1</string></attr></edge>
        <edge from="p5" to="r1"><attr name="label"><string>need2</string></attr></edge>
        <edge from="p5" to="r3"><attr name="label"><string>need3</string></attr></edge>
    </graph>
</gxl>
