import { useState } from "react";
import { DownloadSimple } from "@phosphor-icons/react";
import { useApp } from "../app-context";
import { useStore } from "../store";
import { IS_LIVE } from "../api";
import { ROLE_INFO, scopedMembers } from "../roles";
import { DEPARTMENTS } from "../data";
import { PageHeader, Tabs, Select, PanelTitle, exportCsv } from "../components";
import {
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  AreaChart,
  Area,
} from "recharts";

const COLORS = ["#3774ff", "#f33545", "#1ab6a4", "#ffb237", "#8b6cf4"];
const chartData = [
  { name: "教职工党员", value: 412 },
  { name: "学生党员", value: 768 },
  { name: "管理人员", value: 106 },
];
const monthly = [
  { name: "5月", 学习活动: 35, 主题党日: 22 },
  { name: "6月", 学习活动: 48, 主题党日: 31 },
  { name: "7月", 学习活动: 42, 主题党日: 28 },
  { name: "8月", 学习活动: 28, 主题党日: 18 },
  { name: "9月", 学习活动: 66, 主题党日: 42 },
  { name: "10月", 学习活动: 78, 主题党日: 50 },
];
export function Analytics() {
  const { data } = useStore();
  const { session } = useApp();
  const visibleMembers = scopedMembers(data, session, IS_LIVE);
  const globalScope = ["all", "school"].includes(
    ROLE_INFO[session.user.role].scope,
  );
  const [tab, setTab] = useState("党员情况");
  const [scope, setScope] = useState(
    globalScope ? "全校" : session.user.department,
  );
  const [year, setYear] = useState("2026");
  const [degree, setDegree] = useState("学历");
  const scopedTotal =
    scope === "全校"
      ? visibleMembers.length
      : visibleMembers.filter((m) => m.department === scope).length;
  const factor = scopedTotal / 1286;
  const values = chartData.map((d, i) => ({
    ...d,
    value:
      i === 2
        ? Math.max(
            0,
            scopedTotal - Math.round(412 * factor) - Math.round(768 * factor),
          )
        : Math.round(d.value * factor),
  }));
  const ranking = (globalScope ? DEPARTMENTS : [session.user.department])
    .map((d) => ({
      name: d.replace("科学与技术", "").replace("学院", ""),
      value: visibleMembers.filter(
        (m) =>
          m.department === d && (scope === "全校" || m.department === scope),
      ).length,
    }))
    .filter((d) => d.value > 0)
    .sort((a, b) => b.value - a.value)
    .slice(0, 5);
  return (
    <section className="panel workspace-panel analytics-page">
      <PageHeader
        title="数据分析"
        subtitle="用数据看见变化，以分析推动提升"
        action={
          <div className="inline-controls">
            <Select
              label="统计年度"
              value={year}
              onChange={(e) => setYear(e.target.value)}
            >
              <option>2026</option>
              <option>2025</option>
              <option>2024</option>
            </Select>
            <button
              className="button secondary"
              onClick={() =>
                exportCsv(
                  [
                    ["统计年度", "组织范围", "类别", "人数"],
                    ...values.map((v) => [
                      year,
                      scope,
                      v.name,
                      year === "2026" ? v.value : Math.round(v.value * 0.92),
                    ]),
                  ],
                  "党建数据.csv",
                )
              }
            >
              <DownloadSimple size={16} />
              导出数据
            </button>
          </div>
        }
      />
      <Tabs
        items={["党员情况", "学习情况", "活动参与", "考核评价"]}
        active={tab}
        onChange={setTab}
      />
      <div className="analytics-toolbar">
        <div className="segmented">
          {(globalScope
            ? ["全校", DEPARTMENTS[0], DEPARTMENTS[1]]
            : [session.user.department]
          ).map((s, i) => (
            <button
              key={s}
              className={scope === s ? "active" : ""}
              onClick={() => setScope(s)}
            >
              {i === 0 ? s : i === 1 ? "计算机学院" : "机械学院"}
            </button>
          ))}
        </div>
        <span className="muted small-text">{year}年度 · 统计概览</span>
      </div>
      {tab === "党员情况" ? (
        <>
          <div className="chart-grid">
            <div className="chart-panel">
              <PanelTitle title="党员类型分布" />
              <div className="donut-layout">
                <div className="donut-wrap">
                  <ResponsiveContainer width="100%" height={230}>
                    <PieChart>
                      <Pie
                        isAnimationActive={false}
                        data={values}
                        innerRadius={76}
                        outerRadius={101}
                        dataKey="value"
                        startAngle={90}
                        endAngle={-270}
                        stroke="none"
                        paddingAngle={2}
                      >
                        {values.map((v, i) => (
                          <Cell key={v.name} fill={COLORS[i]} />
                        ))}
                      </Pie>
                      <Tooltip />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="donut-center">
                    <strong>
                      {(year === "2026"
                        ? scopedTotal
                        : Math.round(scopedTotal * 0.92)
                      ).toLocaleString()}
                    </strong>
                    <span>党员总数 / 人</span>
                  </div>
                </div>
                <div className="chart-legend">
                  {values.map((v, i) => (
                    <div key={v.name}>
                      <i style={{ background: COLORS[i] }} />
                      <span>{v.name}</span>
                      <b>
                        {year === "2026" ? v.value : Math.round(v.value * 0.92)}
                      </b>
                      <small>
                        {scopedTotal
                          ? ((v.value / scopedTotal) * 100).toFixed(1)
                          : 0}
                        %
                      </small>
                    </div>
                  ))}
                </div>
              </div>
            </div>
            <div className="chart-panel">
              <PanelTitle title="党员发展趋势" />
              <ResponsiveContainer width="100%" height={240}>
                <AreaChart
                  data={[
                    { name: "2022", 人数: 980 },
                    { name: "2023", 人数: 1068 },
                    { name: "2024", 人数: 1126 },
                    { name: "2025", 人数: 1198 },
                    { name: "2026", 人数: scopedTotal },
                  ]}
                  margin={{ top: 20, right: 20, left: -15, bottom: 0 }}
                >
                  <CartesianGrid
                    strokeDasharray="3 4"
                    vertical={false}
                    stroke="#eceff4"
                  />
                  <XAxis
                    dataKey="name"
                    tickLine={false}
                    axisLine={false}
                    fontSize={11}
                  />
                  <YAxis tickLine={false} axisLine={false} fontSize={11} />
                  <Tooltip />
                  <Area
                    isAnimationActive={false}
                    type="monotone"
                    dataKey="人数"
                    stroke="#ed3541"
                    fill="#fff0f0"
                    strokeWidth={2}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="chart-grid">
            <div className="chart-panel">
              <PanelTitle title="党员性别结构" />
              <div className="gender-chart">
                {[
                  { label: "男党员", percent: 62.3, color: "blue" },
                  { label: "女党员", percent: 37.7, color: "red" },
                ].map((x) => (
                  <div key={x.label}>
                    <span className={`gender-label ${x.color}`}>{x.label}</span>
                    <div className="progress-track">
                      <div
                        className={x.color}
                        style={{ width: `${x.percent}%` }}
                      />
                    </div>
                    <b>{x.percent}%</b>
                  </div>
                ))}
              </div>
              <div className="education-head">
                <PanelTitle title="党员学历结构" />
                <div className="segmented">
                  <button
                    className={degree === "学历" ? "active" : ""}
                    onClick={() => setDegree("学历")}
                  >
                    学历
                  </button>
                  <button
                    className={degree === "年龄" ? "active" : ""}
                    onClick={() => setDegree("年龄")}
                  >
                    年龄
                  </button>
                </div>
              </div>
              <div className="education-chips">
                {(degree === "学历"
                  ? ["本科 56.2%", "硕士 28.6%", "博士 12.8%", "其他 2.4%"]
                  : [
                      "25岁以下 48.6%",
                      "26–35岁 24.2%",
                      "36–50岁 18.4%",
                      "50岁以上 8.8%",
                    ]
                ).map((s) => (
                  <span key={s}>{s}</span>
                ))}
              </div>
            </div>
            <div className="chart-panel">
              <PanelTitle title="党员学院分布（Top 5）" />
              <ResponsiveContainer width="100%" height={220}>
                <BarChart
                  data={ranking}
                  layout="vertical"
                  margin={{ left: 15, right: 35, top: 15 }}
                >
                  <XAxis type="number" hide />
                  <YAxis
                    type="category"
                    dataKey="name"
                    width={90}
                    tickLine={false}
                    axisLine={false}
                    fontSize={11}
                  />
                  <Tooltip />
                  <Bar
                    isAnimationActive={false}
                    dataKey="value"
                    fill="#76a0ff"
                    radius={[0, 3, 3, 0]}
                    barSize={17}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      ) : tab === "学习情况" || tab === "活动参与" ? (
        <div className="chart-panel large-chart">
          <PanelTitle
            title={tab === "学习情况" ? "月度学习与活动趋势" : "活动参与趋势"}
          />
          <ResponsiveContainer width="100%" height={370}>
            <BarChart
              data={monthly}
              margin={{ top: 30, right: 35, left: 5, bottom: 15 }}
            >
              <CartesianGrid vertical={false} strokeDasharray="3 4" />
              <XAxis dataKey="name" tickLine={false} axisLine={false} />
              <YAxis tickLine={false} axisLine={false} />
              <Tooltip />
              <Legend />
              <Bar
                isAnimationActive={false}
                dataKey="学习活动"
                fill="#427dff"
                radius={[4, 4, 0, 0]}
                barSize={25}
              />
              <Bar
                isAnimationActive={false}
                dataKey="主题党日"
                fill="#f13b49"
                radius={[4, 4, 0, 0]}
                barSize={25}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="chart-panel large-chart">
          <PanelTitle title="年度考核材料完成情况" />
          {[
            { label: "组织建设", value: 96 },
            { label: "党员教育", value: 92 },
            { label: "组织生活", value: 88 },
            { label: "作用发挥", value: 85 },
          ].map((x) => (
            <div className="assessment-progress" key={x.label}>
              <span>{x.label}</span>
              <div className="progress-track">
                <div className="red" style={{ width: x.value + "%" }} />
              </div>
              <b>{x.value}%</b>
            </div>
          ))}
        </div>
      )}
      <div className="page-note">
        统计结果用于工作分析，正式考核以经审核的业务记录与佐证材料为准。
      </div>
    </section>
  );
}
