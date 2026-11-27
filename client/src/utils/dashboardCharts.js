import { statusMeta } from './dashboard'

export function trendOption(items = []) {
  return {
    tooltip: { trigger: 'axis', confine: true },
    legend: {
      data: ['通过', '失败 / 错误', '跳过 / 其他', '通过率'],
      top: 0,
      right: 0,
      icon: 'roundRect',
      itemWidth: 10,
      itemHeight: 7,
    },
    grid: { left: 42, right: 48, top: 48, bottom: 30 },
    xAxis: {
      type: 'category',
      data: items.map((i) => i.date.slice(5)),
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: { color: '#8b97ab', hideOverlap: true },
    },
    yAxis: [
      {
        type: 'value',
        minInterval: 1,
        axisLabel: { color: '#8b97ab' },
        splitLine: {
          lineStyle: { color: 'rgba(145,160,183,.14)', type: 'dashed' },
        },
      },
      {
        type: 'value',
        min: 0,
        max: 100,
        axisLabel: { formatter: '{value}%', color: '#8b97ab' },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '通过',
        type: 'bar',
        stack: 'executions',
        barMaxWidth: 18,
        data: items.map((i) => i.passed),
        itemStyle: { color: '#7c91f3' },
      },
      {
        name: '失败 / 错误',
        type: 'bar',
        stack: 'executions',
        barMaxWidth: 18,
        data: items.map((i) => (i.failed || 0) + (i.error || 0)),
        itemStyle: { color: '#f3a2ab' },
      },
      {
        name: '跳过 / 其他',
        type: 'bar',
        stack: 'executions',
        barMaxWidth: 18,
        data: items.map((i) =>
          Math.max(0, i.total - i.passed - (i.failed || 0) - (i.error || 0)),
        ),
        itemStyle: { color: '#a6b0c3', borderRadius: [3, 3, 0, 0] },
      },
      {
        name: '通过率',
        type: 'line',
        yAxisIndex: 1,
        smooth: false,
        connectNulls: false,
        symbol: 'circle',
        symbolSize: 5,
        data: items.map((i) => i.pass_rate),
        itemStyle: { color: '#20a781' },
        lineStyle: { width: 2.5 },
        tooltip: { valueFormatter: (v) => (v == null ? '无样本' : `${v}%`) },
      },
    ],
  }
}

export function distributionOption(items = []) {
  return {
    tooltip: {
      trigger: 'item',
      confine: true,
      formatter: '{b}：{c} 步骤（{d}%）',
    },
    series: [
      {
        type: 'pie',
        radius: ['66%', '82%'],
        center: ['50%', '50%'],
        label: { show: false },
        emphasis: { scaleSize: 4, label: { show: false } },
        avoidLabelOverlap: true,
        data: items
          .filter((i) => i.count > 0)
          .map((i) => ({
            name: statusMeta[i.status]?.label || i.status,
            value: i.count,
            itemStyle: {
              color: statusMeta[i.status]?.color || '#a6b0c3',
              borderRadius: 4,
            },
          })),
      },
    ],
  }
}
