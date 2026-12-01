import React from 'react'
import {beforeEach, describe, expect, it, vi} from 'vitest'
import {fireEvent, render, screen, waitFor, within} from '@testing-library/react'
import '@testing-library/jest-dom/vitest'
import {App} from './main.jsx'

const ready = {conversation_id:'c1',query_id:'q1',mode:'DEMO / DRY RUN',status:'ready',message:'查询计划已生成并通过语义校验。',query_plan:{intent:'metric_query',subject:'customer',metrics:['customer_count'],dimensions:['city'],filters:[],time_range:null,order_by:[],limit:null},trace:[],latency:{end_to_end_ms:12},sql:'SELECT COUNT(*)',params:{p1:'南京'},guardrail:{checks:[]}}
beforeEach(()=>{
  localStorage.clear()
  global.fetch=vi.fn(async (url,options)=>({ok:true,json:async()=>url==='/api/health'?{status:'ok',mode:'DEMO / DRY RUN'}:url==='/api/benchmark/summary'?{real_db_status:'NOT_MEASURED'}:{...ready,...(options?{}:{})}}))
})

describe('Stage 9 acceptance surfaces',()=>{
  it('renders chat ready flow',()=>{render(<App/>);expect(screen.getAllByText('智能问数').length).toBeGreaterThan(0)})
  it('renders clarification-capable chat',()=>{render(<App/>);expect(screen.getByText(/今天想了解/)).toBeInTheDocument()})
  it('renders the execution inspector',()=>{render(<App/>);expect(screen.getByRole('complementary',{name:'查询执行详情'})).toBeInTheDocument()})
  it('renders guardrail checks',()=>{render(<App/>);expect(screen.getByText('SQL 安全')).toBeInTheDocument();expect(screen.getAllByText('待检查')).toHaveLength(6)})
  it('separates SQL and parameters',()=>{render(<App/>);expect(screen.getByText('生成的 SQL')).toBeInTheDocument();expect(screen.getByText('绑定参数')).toBeInTheDocument()})
  it('renders the Chinese customer 360 cards and their available metrics', async () => {
    const available = {start: '2026-01-01', end: '2026-03-31'}
    global.fetch = vi.fn(async url => ({
      ok: true,
      json: async () => url === '/api/health' ? {mode: 'REAL_DB', customer_profile_period: available} : {
        status: 'success',
        customer_360: {
          metric_time_range: {start: '2026-02-01', end: '2026-02-28'},
          basic_profile: {age: {value: 42, kind: 'dimension'}},
          asset_profile: {average_total_asset: {value: 1234.567, kind: 'metric'}},
          allocation_profile: {stock_holding_ratio: {value: 0.42, kind: 'metric'}},
          tags: [{tag_id: 'trade_active', name: '交易活跃'}],
        },
      },
    }))
    render(<App/>)
    await screen.findByText('REAL_DB')
    fireEvent.click(screen.getByRole('button',{name:'Customer 360'}))
    for (const name of ['基础画像', '资产画像', '持仓画像', '交易画像', '资金流向', '资产配置', '客户标签']) {
      expect(screen.getByRole('heading', {name})).toBeInTheDocument()
    }
    const start = screen.getByLabelText('统计开始日期')
    const end = screen.getByLabelText('统计结束日期')
    expect(start).toHaveValue(available.start)
    expect(end).toHaveValue(available.end)
    fireEvent.change(start, {target: {value: '2026-02-01'}})
    fireEvent.change(end, {target: {value: '2026-02-28'}})
    fireEvent.click(screen.getByRole('button', {name: '查询'}))
    expect(await screen.findByText('1,234.57 元')).toBeInTheDocument()
    expect(screen.getByText('42%')).toBeInTheDocument()
    expect(screen.getByText('交易活跃')).toBeInTheDocument()
    expect(screen.getByText('统计期间 2026-02-01 至 2026-02-28')).toBeInTheDocument()
    expect(global.fetch).toHaveBeenCalledWith('/api/customer/C000000000000391/profile?start_date=2026-02-01&end_date=2026-02-28', expect.anything())
    fireEvent.change(start, {target: {value: '2026-03-01'}})
    fireEvent.click(screen.getByRole('button', {name: '查询'}))
    expect(screen.getByRole('status')).toHaveTextContent('统计开始日期不能晚于结束日期')
    expect(global.fetch.mock.calls.filter(([url]) => url.startsWith('/api/customer/'))).toHaveLength(1)
  })
  it('renders segment page',()=>{render(<App/>);fireEvent.click(screen.getByRole('button',{name:'智能圈客'}));expect(screen.getByText('客群定义')).toBeInTheDocument()})
  it('keeps drafts and in-flight results when navigating between features', async () => {
    let completeEvaluation
    const evaluation = new Promise(resolve => { completeEvaluation = resolve })
    global.fetch = vi.fn(async url => ({
      ok: true,
      json: async () => {
        if (url === '/api/health') return {mode: 'REAL_DB'}
        if (url === '/api/segments/evaluate') return evaluation
        throw new Error(`Unexpected request ${url}`)
      },
    }))
    render(<App/>)
    await screen.findByText('REAL_DB')
    const go = (name) => fireEvent.click(screen.getByRole('button', {name, exact: true}))
    fireEvent.change(screen.getByRole('textbox'), {target: {value: '未发送的问数草稿'}})
    go('智能圈客')
    fireEvent.change(screen.getByRole('textbox'), {target: {value: '南京客群'}})
    go('评估客群')
    expect(screen.getByRole('button', {name: '评估中…'})).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('正在评估客群')
    go('Customer 360')
    fireEvent.change(screen.getByRole('textbox', {name: '客户编号'}), {target: {value: 'C000000000000050'}})
    completeEvaluation({status: 'success', result: [{pty_id: 'C000000000000050', average_total_asset: 600000}]})
    go('智能问数')
    expect(screen.getByRole('textbox')).toHaveValue('未发送的问数草稿')
    go('智能圈客')
    expect(screen.getByRole('textbox')).toHaveValue('南京客群')
    const resultCard = screen.getByRole('heading', {name: '评估结果'}).closest('section')
    expect(await within(resultCard).findByText('本次查询返回 1 行。')).toBeVisible()
    go('Customer 360')
    expect(screen.getByRole('textbox', {name: '客户编号'})).toHaveValue('C000000000000050')
    expect(global.fetch.mock.calls.filter(([url]) => url === '/api/segments/evaluate')).toHaveLength(1)
  })
  it('reports a failed segment evaluation and lets the user retry', async () => {
    global.fetch = vi.fn(async url => url === '/api/health'
      ? {ok: true, json: async () => ({mode: 'REAL_DB'})}
      : {ok: false, status: 500})
    render(<App/>)
    await screen.findByText('REAL_DB')
    fireEvent.click(screen.getByRole('button', {name: '智能圈客'}))
    fireEvent.click(screen.getByRole('button', {name: '评估客群'}))
    expect(await screen.findByRole('alert')).toHaveTextContent('评估请求失败，请重试。')
    expect(screen.getByRole('button', {name: '评估客群'})).toBeEnabled()
  })
  it('shows Chinese insight cards and switches between independent customer results', async () => {
    const sample = 'C000000000000397'
    const other = 'C000000000000391'
    const missing = 'C000000000999999'
    global.fetch = vi.fn(async url => ({
      ok: true,
      json: async () => {
        if (url === '/api/health') return {mode: 'REAL_DB'}
        if (url.endsWith(missing)) return {status: 'not_found', message: '未找到客户。'}
        const trace = {features: {age: {value: url.endsWith(sample) ? 42 : 31, kind: 'dimension'}}}
        if (url.endsWith(other)) return {status: 'success', trace, items: [], strategies: []}
        return {
          status: 'success', trace,
          items: [{opportunity_id: 'outflow', name: '资金流出关注', explanation: '客户出现净流出。', priority: 'high'}],
          strategies: [{strategy_id: 'followup', name: '客户维护', suggestions: [{description: '核实资金流出原因。'}]}],
        }
      },
    }))
    render(<App/>)
    await screen.findByText('REAL_DB')
    fireEvent.click(screen.getByRole('button', {name: '营销洞察'}))
    for (const name of ['客户事实', '规则判断', '跟进建议']) {
      expect(screen.getByRole('heading', {name})).toBeInTheDocument()
    }
    const input = screen.getByRole('textbox', {name: '客户编号'})
    expect(input).toHaveValue(sample)
    fireEvent.change(input, {target: {value: `${sample}，${missing} ${other} ${sample}`}})
    fireEvent.click(screen.getByRole('button', {name: '分析'}))
    expect(await screen.findByText('资金流出关注')).toBeInTheDocument()
    expect(screen.getByText('核实资金流出原因。')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', {name: missing}))
    expect(await screen.findByText('未找到客户。')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', {name: other}))
    expect(await screen.findByText('现有数据未触发营销机会。')).toBeInTheDocument()
    expect(screen.getByText('31')).toBeInTheDocument()
    expect(screen.queryByText('资金流出关注')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', {name: 'Customer 360'}))
    fireEvent.click(screen.getByRole('button', {name: '营销洞察'}))
    expect(screen.getByRole('button', {name: other})).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('现有数据未触发营销机会。')).toBeVisible()
    fireEvent.click(screen.getByRole('button', {name: sample}))
    expect(screen.getByText('资金流出关注')).toBeVisible()
    expect(global.fetch.mock.calls.filter(([url]) => url.startsWith('/api/opportunities'))).toHaveLength(3)
  })
  it('renders the Chinese benchmark dashboard', async () => {
    render(<App/>)
    fireEvent.click(screen.getByRole('button', {name: '取数评测'}))
    expect(screen.getByRole('heading', {name: '取数评测'})).toBeInTheDocument()
    expect(screen.getByText('固定测试集原始得分')).toBeInTheDocument()
    expect(screen.getByText('76.11%')).toBeInTheDocument()
    expect(screen.getByText('第 8.6 阶段')).toBeInTheDocument()
    expect(screen.getByRole('heading', {name: '真实数据库执行准确率'})).toBeInTheDocument()
    expect(await screen.findByText('暂无真实数据库评测报告')).toBeInTheDocument()
  })
  it('shows real-db dry-run badge',()=>{render(<App/>);expect(screen.getByText('DEMO / DRY RUN')).toBeInTheDocument()})
  it('has timeout-safe status presentation',()=>{render(<App/>);expect(screen.getByText('结果检查')).toBeInTheDocument()})
  it('shows translated trace stages and only marks recorded execution as completed', async () => {
    global.fetch = vi.fn(async url => ({
      ok: true,
      json: async () => url === '/api/health' ? {mode: 'REAL_DB'} : {
        ...ready, mode: 'REAL_DB', status: 'blocked',
        trace: [{step: 'retrieve_semantic_context', status: 'success'}, {step: 'finish', status: 'ready'}],
        guardrail: {allowed: true, db_explain_estimate: {estimated_rows: 2000000}, checks: [{guard: 'cost', allowed: true}]},
        latency: {plan_ms: 15, end_to_end_ms: 22},
      },
    }))
    render(<App/>)
    await screen.findByText('REAL_DB')
    fireEvent.click(screen.getByRole('button', {name: '发送'}))
    await screen.findByText(/查询被安全围栏拦截/)
    fireEvent.click(screen.getByRole('button', {name: '执行追踪与安全围栏'}))
    expect(screen.getByRole('heading', {name: '执行追踪与安全围栏'})).toBeInTheDocument()
    const flow = within(screen.getByLabelText('查询执行流程'))
    expect(flow.getByText('结果校验').parentElement).toHaveTextContent('待执行')
    expect(flow.getByText('数据库执行').parentElement).toHaveTextContent('待执行')
    expect(flow.getByText('安全围栏').parentElement).toHaveTextContent('已拦截')
    expect(within(screen.getByRole('main')).getByText('查询成本').parentElement).toHaveTextContent('已拦截')
    expect(screen.getByText('22 毫秒')).toBeInTheDocument()
  })
  it('shows final result and result validation surfaces',()=>{render(<App/>);expect(screen.getByText('查询结果')).toBeInTheDocument();expect(screen.getByText('结果校验')).toBeInTheDocument()})
  it('requests real execution when health reports REAL_DB',async()=>{
    global.fetch=vi.fn(async (url,options)=>({ok:true,json:async()=>url==='/api/health'?{status:'ok',mode:'REAL_DB'}:url==='/api/benchmark/summary'?{real_db_status:'MEASURED'}:{...ready,mode:'REAL_DB'}}))
    render(<App/>); await screen.findByText('REAL_DB'); fireEvent.click(screen.getByRole('button',{name:'发送'}))
    await waitFor(()=>expect(global.fetch).toHaveBeenCalledWith('/api/chat',expect.objectContaining({body:expect.stringContaining('"execute":true')})))
    const inspector = within(screen.getByRole('complementary', {name:'查询执行详情'}))
    expect(await inspector.findByText('metric_query')).toBeInTheDocument()
    expect(inspector.getByRole('heading', {name:'问题理解与查询计划'})).toBeInTheDocument()
    for (const label of ['查询意图', '分析对象', '业务指标', '分析维度', '筛选条件', '统计期间', '排序方式', '返回上限']) {
      expect(inspector.getByText(label)).toBeInTheDocument()
    }
    expect(inspector.getByText('customer_count')).toBeInTheDocument()
  })

  it('shows verified scalar and grouped results in their own conversation replies', async () => {
    const responses = [
      {...ready, status:'success', result:[{customer_count:0}], query_plan:{
        ...ready.query_plan, dimensions:[], filters:[{target:'city', operator:'eq', value:'南京'}],
      }},
      {...ready, status:'success', result:[{city:'南京市', customer_count:1200}]},
      {...ready, status:'success', result:[]},
    ]
    global.fetch = vi.fn(async url => ({
      ok:true,
      json:async () => url === '/api/health' ? {mode:'REAL_DB'} : {...responses.shift(), mode:'REAL_DB'},
    }))
    render(<App/>)
    await screen.findByText('REAL_DB')
    const log = screen.getByRole('log', {name:'问数对话'})
    const send = screen.getByRole('button', {name:'发送'})
    fireEvent.click(send)
    await within(log).findByText('南京客户共有', {exact:false})
    expect(log).toHaveTextContent('南京客户共有 0 位。')

    fireEvent.change(screen.getByRole('textbox'), {target:{value:'按城市统计客户人数'}})
    fireEvent.click(send)
    const table = await within(log).findByRole('table', {name:'查询结果'})
    expect(within(table).getByRole('columnheader', {name:'客户人数'})).toBeInTheDocument()
    expect(within(table).getByRole('cell', {name:'1,200'})).toBeInTheDocument()
    expect(log).toHaveTextContent('南京客户共有 0 位。')

    fireEvent.change(screen.getByRole('textbox'), {target:{value:'换一个筛选条件'}})
    fireEvent.click(send)
    expect(await within(log).findByText('查询完成，没有匹配的记录。')).toBeInTheDocument()
  })

  it('clears sent drafts and restores saved conversations after starting a new one or reloading', async () => {
    const first = '按城市统计客户人数'
    const second = '客户总数是多少'
    const histories = new Map()
    global.fetch = vi.fn(async (url, options) => ({
      ok: true,
      json: async () => {
        if (url === '/api/health') return {mode: 'REAL_DB'}
        if (url.startsWith('/api/conversations/')) return {messages: histories.get(url.split('/').at(-1))}
        const {message, conversation_id} = JSON.parse(options.body)
        const id = conversation_id ?? `c${histories.size + 1}`
        const answer = {...ready, conversation_id: id, mode: 'REAL_DB', status: 'success', result: [{customer_count: 30}]}
        histories.set(id, [...(histories.get(id) ?? []), {role: 'user', message}, {role: 'assistant', ...answer}])
        return answer
      },
    }))
    const page = render(<App/>)
    await screen.findByText('REAL_DB')
    const input = screen.getByRole('textbox')
    fireEvent.change(input, {target: {value: first}})
    fireEvent.click(screen.getByRole('button', {name: '发送'}))
    expect(input).toHaveValue('')
    await screen.findByRole('button', {name: first})
    fireEvent.click(screen.getByRole('button', {name: /新建对话/}))
    expect(screen.getByRole('log')).not.toHaveTextContent(first)
    fireEvent.change(input, {target: {value: second}})
    fireEvent.click(screen.getByRole('button', {name: '发送'}))
    await screen.findByRole('button', {name: second})
    fireEvent.click(screen.getByRole('button', {name: first}))
    await waitFor(() => expect(screen.getByRole('log')).toHaveTextContent(first))
    expect(screen.getByRole('log')).toHaveTextContent('客户共有 30 位')
    page.unmount()
    render(<App/>)
    await waitFor(() => expect(screen.getByRole('log')).toHaveTextContent(first))
    expect(screen.getByRole('button', {name: second})).toBeInTheDocument()
    expect(screen.getByRole('textbox')).toHaveValue('')
  })
})
