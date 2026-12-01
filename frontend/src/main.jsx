import React, {useEffect, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, BarChart3, Bot, ChevronDown, CircleUserRound, Database, GitBranch, LayoutDashboard, Search, Send, ShieldCheck, Target, UsersRound} from 'lucide-react'
import './styles.css'

const nav = [
  ['智能问数', Bot], ['智能圈客', UsersRound], ['Customer 360', CircleUserRound],
  ['营销洞察', Target], ['取数评测', BarChart3], ['执行追踪与安全围栏', GitBranch],
]
const samples = ['南京客户有多少？', '2026年Q1南京客户日均资产是多少？', '筛选日均资产超过50万的客户。']

async function api(path, options) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options})
  if (!response.ok) throw new Error(`服务返回 ${response.status}`)
  return response.json()
}

function Badge({mode}) { return <span className={`mode ${mode?.startsWith('REAL') ? 'real' : 'demo'}`}><Database size={14}/>{mode || 'DEMO / DRY RUN'}</span> }
function State({value='PASS', label=value}) { return <span className={`state ${value.toLowerCase()}`}>{label}</span> }

function PlanCard({plan}) {
  if (!plan) return <Empty text="提交问题后，这里会显示理解结果和查询计划。"/>
  const items = [
    ['查询意图', plan.intent],
    ['分析对象', plan.subject],
    ['业务指标', plan.metrics?.join(', ') || '—'],
    ['分析维度', plan.dimensions?.join(', ') || '—'],
    ['筛选条件', `${plan.filters?.length || 0} 条`],
    ['统计期间', plan.time_range ? JSON.stringify(plan.time_range) : '—'],
    ['排序方式', plan.order_by?.length ? JSON.stringify(plan.order_by) : '—'],
    ['返回上限', plan.limit ?? '—'],
  ]
  return <div><div className="plan-grid">{items.map(([k,v])=><div className="plan-item" key={k}><span>{k}</span><strong>{v}</strong></div>)}</div><details><summary>查看原始 JSON <ChevronDown size={14}/></summary><pre>{JSON.stringify(plan,null,2)}</pre></details></div>
}

const guardLabels = {Schema:'表和字段', Security:'SQL 安全', Join:'表关联', Cost:'查询成本', Parameters:'参数校验', Result:'结果检查'}
const guardStatuses = {PASS:'通过', WARN:'有提示', BLOCK:'已拦截', WAIT:'待检查'}

function Guardrail({data, result, localized=false}) {
  const checks = ['Schema', 'Security', 'Join', 'Cost', 'Parameters', 'Result']
  const byName = Object.fromEntries((data?.checks || []).map(x=>[x.guard, x]))
  return <div className="guard-list">{checks.map(name=>{
    const key = name.toLowerCase()
    const schema = byName.schema
    const joinIssues = name === 'Join' && schema?.issues?.filter(issue => issue.code?.includes('JOIN'))
    const joinCheck = name === 'Join' && schema && {allowed: !joinIssues?.length}
    const check = byName[key] || (name === 'Result' ? result : joinCheck)
    const state = name === 'Cost' && data?.db_explain_estimate ? 'BLOCK'
      : check ? (check.allowed ? (check.issues?.length ? 'WARN' : 'PASS') : 'BLOCK') : 'WAIT'
    return <div key={name}><span>{localized ? guardLabels[name] : name}</span><State value={state} label={localized ? guardStatuses[state] : state}/></div>
  })}</div>
}

function Empty({text}) { return <div className="empty"><Activity size={20}/><span>{text}</span></div> }

const resultLabels = {
  customer_count: '客户人数', customer_id: '客户编号', pty_id: '客户编号',
  city: '城市', province: '省份', branch: '营业部', customer_level: '客户等级',
  customer_status: '客户状态', customer_type: '客户类型', gender: '性别', age: '年龄',
  month: '月份', quarter: '季度', date: '日期', product: '产品', product_name: '产品名称',
  average_total_asset: '日均资产', total_asset: '总资产', period_end_asset: '期末资产',
  cash_asset: '现金资产', asset_change: '资产变化', trade_amount: '交易金额',
  trade_count: '交易次数', net_inflow: '净流入', total_inflow: '总流入', total_outflow: '总流出',
  holding_market_value: '持仓市值',
}
const resultNumber = new Intl.NumberFormat('zh-CN', {maximumSignificantDigits: 21})
const resultMessages = {
  ready: '已生成查询计划，尚未执行数据库查询。',
  blocked: '查询被安全围栏拦截，可在右侧查看检查详情。',
  guardrail_blocked: '查询被安全围栏拦截，可在右侧查看检查详情。',
  result_blocked: '查询结果未通过校验，可在右侧查看检查详情。',
  execution_error: '数据库查询执行失败，请重试。',
}

function formatResultValue(value) {
  if (value == null) return '暂无数据'
  if (typeof value === 'number') return resultNumber.format(value)
  if (typeof value === 'boolean') return value ? '是' : '否'
  return typeof value === 'object' ? JSON.stringify(value) : value
}

function QueryAnswer({response}) {
  const {status, result, query_plan: plan, message} = response
  if (status === 'blocked' && response.execution_error?.code === 'DB_EXPLAIN_COST_EXCEEDED') {
    return <span>{message}</span>
  }
  if (status !== 'success') return <span>{resultMessages[status] ?? message}</span>
  if (!Array.isArray(result)) return <span>查询完成，暂无可展示的结果。</span>
  if (result.length === 0) return <span>查询完成，没有匹配的记录。</span>

  const columns = [...new Set(result.flatMap(row => Object.keys(row)))]
  if (result.length === 1 && columns.length === 1) {
    const [column] = columns
    const value = result[0][column]
    const filters = plan?.filters ?? []
    const city = filters.length === 1 && filters[0].target === 'city' &&
      filters[0].operator === 'eq' && typeof filters[0].value === 'string' ? filters[0].value : ''
    if (column === 'customer_count' && value != null) {
      return <span>{city ? `${city}客户共有 ` : '客户共有 '}<strong>{formatResultValue(value)}</strong> 位。</span>
    }
    return <div className="answer-value"><span>{resultLabels[column] ?? column}</span><strong>{formatResultValue(value)}</strong></div>
  }

  return <>
    <span>本次查询返回 {resultNumber.format(result.length)} 行。</span>
    <div className="answer-table" tabIndex={0} role="region" aria-label="查询结果表格">
      <table aria-label="查询结果">
        <thead><tr>{columns.map(column => <th scope="col" key={column}>{resultLabels[column] ?? column}</th>)}</tr></thead>
        <tbody>{result.map((row, index) => <tr key={index}>
          {columns.map(column => <td key={column}>{formatResultValue(row[column])}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </>
}

const historyStorageKey = 'agentic-marketing.chat-history'

function readChatIndex() {
  try {
    const stored = JSON.parse(localStorage.getItem(historyStorageKey))
    if (Array.isArray(stored?.items)) return stored
  } catch {
    // The site can still open a new conversation if storage is unavailable.
  }
  return {active: null, items: []}
}

function ChatPage({mode, setLast}) {
  const [saved, setSaved] = useState(readChatIndex)
  const [query, setQuery] = useState(() => saved.active ? '' : samples[0])
  const [loading, setLoading] = useState(Boolean(saved.active))
  const [messages, setMessages] = useState([])
  const [current, setCurrent] = useState(null)
  const [historyError, setHistoryError] = useState('')
  const messageList = useRef(null)
  useEffect(() => {
    const list = messageList.current
    if (list) list.scrollTop = list.scrollHeight
  }, [messages])
  useEffect(() => {
    try {
      localStorage.setItem(historyStorageKey, JSON.stringify(saved))
    } catch {
      setHistoryError('浏览器无法保存对话列表。')
    }
  }, [saved])
  useEffect(() => {
    if (saved.active) openConversation(saved.active)
  }, [])

  async function openConversation(id) {
    setLoading(true)
    setHistoryError('')
    try {
      const {messages: history} = await api(`/api/conversations/${encodeURIComponent(id)}`)
      const lastAnswer = history.findLast(message => message.role === 'assistant') ?? null
      setMessages(history.map(message => message.role === 'user'
        ? {role: 'user', text: message.message}
        : {role: 'assistant', response: message}))
      setCurrent(lastAnswer)
      setLast(lastAnswer)
      setSaved(previous => ({...previous, active: id}))
      setQuery('')
    } catch {
      setHistoryError('无法加载这段对话，请稍后重试。')
    } finally {
      setLoading(false)
    }
  }

  function startConversation() {
    setSaved(previous => ({...previous, active: null}))
    setHistoryError('')
    setMessages([])
    setQuery('')
    setCurrent(null)
    setLast(null)
  }
  async function submit() {
    if (!query.trim() || loading) return
    const message = query
    setQuery('')
    setLoading(true)
    setMessages(previous => [...previous, {role: 'user', text: message}])
    try {
      const value = await api('/api/chat', {
        method: 'POST',
        body: JSON.stringify({message, conversation_id: saved.active, execute: mode === 'REAL_DB'}),
      })
      const id = value.conversation_id
      setSaved(previous => {
        const existing = previous.items.find(item => item.id === id)
        const title = message.trim().replace(/\s+/g, ' ').slice(0, 48)
        return {active: id, items: [existing ?? {id, title}, ...previous.items.filter(item => item.id !== id)]}
      })
      setCurrent(value)
      setLast(value)
      setMessages(previous => [...previous, {role: 'assistant', response: value}])
    } catch (error) {
      setQuery(draft => draft || message)
      setMessages(previous => [...previous, {role: 'assistant', text: `服务不可用：${error.message}`}])
    } finally {
      setLoading(false)
    }
  }
  return <div className="chat-layout">
    <aside className="history">
      <div className="eyebrow">对话历史</div>
      <button className="new-chat" onClick={startConversation} disabled={loading}>＋ 新建对话</button>
      {saved.items.map(({id, title}) => <button key={id} title={title} aria-current={id === saved.active ? 'true' : undefined} disabled={loading} onClick={() => openConversation(id)}>{title}</button>)}
      {historyError && <p role="status">{historyError}</p>}
      <div className="eyebrow chat-samples">示例问题</div>
      {samples.map(x => <button key={x} onClick={() => setQuery(x)} disabled={loading}>{x}</button>)}
    </aside>
    <section className="chat"><div className="page-title"><div><h1>智能问数</h1><p>从自然语言到可审计、安全的业务结果</p></div><Badge mode={current?.mode || mode}/></div>
      <div className="messages" ref={messageList} role="log" aria-label="问数对话">{messages.length===0?<div className="welcome"><div className="botmark"><Bot/></div><h2>今天想了解什么业务问题？</h2><p>输入问题后，查询结果会显示在这里。</p></div>:messages.map((m,i)=><div key={i} className={`bubble ${m.role}${m.response?.status==='success'?' with-answer':''}`}>{m.response?<QueryAnswer response={m.response}/>:<span>{m.text}</span>}</div>)}</div>
      <div className="composer"><textarea aria-label="输入问题" value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();submit()}}}/><button onClick={submit} disabled={loading || !query.trim()}><Send size={18}/>{loading?'处理中':'发送'}</button></div>
    </section>
    <aside className="inspector" aria-label="查询执行详情">
      <div className="eyebrow">查询执行详情</div>
      <h3>问题理解与查询计划</h3><PlanCard plan={current?.query_plan}/>
      <h3>生成的 SQL</h3><pre className="sql">{current?.sql || '等待生成'}</pre>
      <h3>绑定参数</h3><pre>{JSON.stringify(current?.params || {},null,2)}</pre>
      <h3>安全检查</h3><Guardrail data={current?.guardrail} result={current?.result_validation} localized/>
      <h3>查询结果</h3><pre>{JSON.stringify(current?.result ?? null,null,2)}</pre>
      <h3>结果校验</h3><pre>{JSON.stringify(current?.result_validation ?? null,null,2)}</pre>
      <div className="latency">数据库执行 / 总耗时 <strong>{current?.latency?.db_execution ?? '—'} / {current?.latency?.end_to_end_ms ?? '—'} 毫秒</strong></div>
    </aside>
  </div>
}

function SegmentPage({mode}) {
  const [query, setQuery] = useState('筛选2026年Q1南京日均资产超过50万的客户')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function evaluate(event) {
    event.preventDefault()
    const definition = query.trim()
    if (loading || !definition) return
    setLoading(true)
    setData(null)
    setError('')
    try {
      setData(await api('/api/segments/evaluate', {
        method: 'POST',
        body: JSON.stringify({query: definition, execute: mode === 'REAL_DB'}),
      }))
    } catch {
      setError('评估请求失败，请重试。')
    } finally {
      setLoading(false)
    }
  }

  return <Page title="智能圈客" desc="自然语言定义客群，规则、条件与证据完整可见" mode={mode}>
    <div className="two-col">
      <Card title="客群定义">
        <form onSubmit={evaluate}>
          <textarea className="big-input" aria-label="客群定义" value={query} onChange={event => setQuery(event.target.value)}/>
          <button type="submit" className="primary" disabled={loading || !query.trim()}>{loading ? '评估中…' : '评估客群'}</button>
        </form>
      </Card>
      <Card title="评估结果">
        {loading && <div role="status"><Empty text="正在评估客群，请稍候。"/></div>}
        {error && <p role="alert">{error}</p>}
        {data && <>
          <QueryAnswer response={data}/>
          <details><summary>查看查询计划与评估证据 <ChevronDown size={14}/></summary><pre>{JSON.stringify(data, null, 2)}</pre></details>
        </>}
        {!loading && !error && !data && <Empty text="运行后展示真实安全结果与证据。"/>}
      </Card>
    </div>
  </Page>
}
const profileSections = {
  basic_profile: '基础画像', asset_profile: '资产画像', holding_profile: '持仓画像',
  trading_profile: '交易画像', fund_flow_profile: '资金流向', allocation_profile: '资产配置', tags: '客户标签',
}
const profileLabels = {
  period_start_asset: '期初资产', asset_change_rate: '资产变化率',
  stock_holding_value: '股票持仓市值', fund_holding_value: '基金持仓市值', bond_holding_value: '债券持仓市值',
  wealth_management_holding_value: '理财产品持仓市值', stock_trade_amount: '股票交易金额', fund_trade_amount: '基金交易金额',
  cash_asset_ratio: '现金资产占比', stock_holding_ratio: '股票持仓占比', fund_holding_ratio: '基金持仓占比',
  bond_holding_ratio: '债券持仓占比', wealth_management_holding_ratio: '理财产品持仓占比', parent_branch: '分公司',
}
const profileAmount = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 2})
const profilePercent = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 2})

function profileValue(field, {value, kind}) {
  if (value == null) return '本期无可用数据'
  if (kind !== 'metric' || typeof value !== 'number') return formatResultValue(value)
  if (field.endsWith('_ratio') || field.endsWith('_rate')) return profilePercent.format(value)
  return `${profileAmount.format(value)} ${field === 'trade_count' ? '次' : '元'}`
}

function ProfileCardContents({section, values}) {
  const isTags = section === 'tags'
  const rows = Object.entries(values ?? {})
  if (rows.length === 0 || (!isTags && rows.every(([, item]) => item.value == null))) {
    return <Empty text={isTags ? '本次没有命中的标签。' : '本期无可用数据。'}/>
  }
  return <>
    {isTags ? <ul className="profile-tags">{values.map(tag => <li key={tag.tag_id}>{tag.name}</li>)}</ul>
      : <dl className="profile-fields">{rows.map(([field, item]) => <div key={field}>
        <dt>{profileLabels[field] ?? resultLabels[field] ?? field}</dt>
        <dd>{profileValue(field, item)}</dd>
      </div>)}</dl>}
    <details><summary>查看数据和来源 <ChevronDown size={14}/></summary><pre>{JSON.stringify(values, null, 2)}</pre></details>
  </>
}

function CustomerPage({mode, availablePeriod}) {
  const [id, setId] = useState('C000000000000391')
  const [draftStart, setDraftStart] = useState(null)
  const [draftEnd, setDraftEnd] = useState(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const start = draftStart ?? availablePeriod?.start ?? ''
  const end = draftEnd ?? availablePeriod?.end ?? ''

  async function load(event) {
    event.preventDefault()
    if (!id.trim() || loading) return
    if (start && end && start > end) {
      setError('统计开始日期不能晚于结束日期。')
      return
    }
    const dates = start && end ? `?${new URLSearchParams({start_date: start, end_date: end})}` : ''
    setError('')
    setData(null)
    setLoading(true)
    try {
      setData(await api(`/api/customer/${encodeURIComponent(id.trim())}/profile${dates}`))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setLoading(false)
    }
  }
  const profile = data?.customer_360
  const period = profile?.metric_time_range
  const message = error || data?.message || (data?.profile_warnings?.length ? '部分指标查询未完成，可重新查询。' : '')
  return <Page title="Customer 360" desc="默认脱敏，只展示可追溯的客户画像" mode={mode}>
    <form onSubmit={load}>
      <div className="search">
        <Search size={18}/>
        <input aria-label="客户编号" value={id} onChange={e=>setId(e.target.value)} placeholder="输入客户编号"/>
        <button type="submit" disabled={loading || !id.trim()}>{loading ? '查询中' : '查询'}</button>
      </div>
      <div className="profile-date-range">
        <label>统计开始日期
          <input type="date" value={start} onChange={event => setDraftStart(event.target.value)}
            min={availablePeriod?.start} max={availablePeriod?.end} required={Boolean(availablePeriod || end)}/>
        </label>
        <label>统计结束日期
          <input type="date" value={end} onChange={event => setDraftEnd(event.target.value)}
            min={availablePeriod?.start} max={availablePeriod?.end} required={Boolean(availablePeriod || start)}/>
        </label>
        {availablePeriod && <span>可选范围 {availablePeriod.start} 至 {availablePeriod.end}</span>}
      </div>
    </form>
    {period && <p className="profile-period">统计期间 {period.start} 至 {period.end}</p>}
    {message && <p role="status">{message}</p>}
    <div className="profile-grid">
      {Object.entries(profileSections).map(([section, title]) => <Card title={title} key={section}>
        {profile ? <ProfileCardContents section={section} values={profile[section]}/>
          : <Empty text={loading ? '正在查询' : mode === 'REAL_DB' ? '等待查询' : '需要真实数据库安全结果'}/>}
      </Card>)}
    </div>
  </Page>
}
const opportunitySample = 'C000000000000397'
const opportunityPriorities = {high: '高', medium: '中', low: '低'}

function InsightItems({items, empty, type, children}) {
  if (!items.length) return <Empty text={empty}/>
  return <>
    <ul className="insight-items">{items.map(item => <li className={type} key={item.opportunity_id ?? item.strategy_id}>
      <strong>{item.name}</strong>
      {children(item)}
    </li>)}</ul>
    <details><summary>查看分析详情 <ChevronDown size={14}/></summary><pre>{JSON.stringify(items, null, 2)}</pre></details>
  </>
}

function OpportunityPage({mode}) {
  const [input, setInput] = useState(opportunitySample)
  const [submittedIds, setSubmittedIds] = useState([])
  const [selected, setSelected] = useState(null)
  const [results, setResults] = useState({})
  const [loading, setLoading] = useState(false)
  const customerIds = [...new Set(input.split(/[\s,，、;；]+/).filter(Boolean).map(id => id.toUpperCase()))]

  async function load(event) {
    event.preventDefault()
    if (loading || !customerIds.length) return
    setSubmittedIds(customerIds)
    setSelected(customerIds[0])
    setResults({})
    setLoading(true)
    for (const id of customerIds) {
      let result
      try {
        result = await api(`/api/opportunities?customer_id=${encodeURIComponent(id)}`)
      } catch {
        result = {status: 'request_failed', message: '请求失败，请重试。'}
      }
      setResults(previous => ({...previous, [id]: result}))
    }
    setLoading(false)
  }

  const result = selected ? results[selected] : null
  const data = result?.status === 'success' ? result : null
  const pending = selected && !result
  const period = data?.trace?.time_range
  const partial = data?.profile_warnings?.length > 0
  const facts = Object.fromEntries(Object.entries(data?.trace?.features ?? {}).filter(([, item]) => item.value != null))
  const empty = pending ? '正在等待分析结果…' : result ? '暂无分析结果。' : '输入客户编号后点击分析。'

  return <Page title="营销洞察" desc="事实、规则判断与建议严格分层" mode={mode}>
    <form className="search" onSubmit={load}>
      <Search size={18}/>
      <input aria-label="客户编号" aria-describedby="insight-id-help" value={input} onChange={event => setInput(event.target.value)} placeholder="输入一个或多个客户编号"/>
      <button type="submit" disabled={loading || !customerIds.length}>{loading ? '分析中' : '分析'}</button>
    </form>
    <p id="insight-id-help" className="profile-period">多个客户编号可用逗号或空格隔开。</p>
    {submittedIds.length > 1 && <div className="insight-customers" role="group" aria-label="客户分析结果">
      {submittedIds.map(id => <button key={id} type="button" aria-pressed={selected === id} onClick={() => setSelected(id)}>{id}</button>)}
    </div>}
    {selected && <p className="profile-period">当前客户 {selected}{period?.start && period?.end && ` · 统计期间 ${period.start} 至 ${period.end}`}</p>}
    {result && !data && <p role="status">{result.message ?? '暂时无法完成分析，请重试。'}</p>}
    {partial && <p role="status">部分指标查询未完成，规则判断仅依据已取得的数据。</p>}
    <div className="insight-grid">
      <Card title="客户事实">
        {data && Object.keys(facts).length ? <ProfileCardContents section="facts" values={facts}/>
          : <Empty text={data ? '本次没有取得客户事实。' : empty}/>}
      </Card>
      <Card title="规则判断">
        {data ? <InsightItems items={data.items ?? []} type="decision" empty="现有数据未触发营销机会。">
          {item => <>
            <p>{item.explanation}</p>
            {opportunityPriorities[item.priority] && <small>优先级 {opportunityPriorities[item.priority]}</small>}
          </>}
        </InsightItems> : <Empty text={empty}/>}
      </Card>
      <Card title="跟进建议">
        {data ? <InsightItems items={data.strategies ?? []} type="suggestion" empty="本次没有可展示的跟进建议。">
          {item => item.suggestions.map(suggestion => <p key={suggestion.description}>{suggestion.description}</p>)}
        </InsightItems> : <Empty text={empty}/>}
      </Card>
    </div>
  </Page>
}

function BenchmarkPage({mode}) {
  const [data,setData]=useState(null); useEffect(()=>{api('/api/benchmark/summary').then(setData).catch(()=>{})},[])
  const h=data?.headline||{raw_frozen:76.11,adjudicated:91.15,semantic_raw:83.33,generalization_f1:87.27,sql_dry_run:93.33,multi_turn:80,end_to_end_dry_run:85,hallucination_handling:100,guardrail:100,stability:100}
  const labels = {
    raw_frozen: '固定测试集原始得分', adjudicated: '人工复核得分', semantic_raw: '语义理解正确率',
    generalization_f1: '泛化识别 F1 分数', sql_dry_run: 'SQL 试运行通过率', multi_turn: '多轮对话通过率',
    end_to_end_dry_run: '端到端试运行通过率', hallucination_handling: '幻觉处理通过率',
    guardrail: '安全围栏测试通过率', stability: '输出稳定率',
  }
  const stages = data?.evolution?.labels ?? ['Initial', 'Stage 8.2', 'Stage 8.3', 'Stage 8.4', 'Stage 8.5', 'Stage 8.6']
  const semanticScores = [26.67, 83.33, 83.33, 83.33, 83.33, 83.33]
  return <Page title="取数评测" desc="查看固定测试集成绩、各阶段语义理解得分及真实数据库评测状态" mode={mode}>
    <div className="metric-grid">{Object.entries(h).map(([key, value]) => <div className="metric" key={key}>
      <span>{labels[key]}</span><strong>{value}%</strong><i style={{width: `${value}%`}}/>
    </div>)}</div>
    <Card title="语义理解评测演进">
      <div className="trend">{stages.map((stage, index) => <div key={stage}>
        <span>{stage === 'Initial' ? '初始版本' : stage.replace(/^Stage (.+)$/, '第 $1 阶段')}</span>
        <b>{semanticScores[index]}%</b>
      </div>)}</div>
    </Card>
    <Card title="真实数据库执行准确率">
      <Empty text={data?.real_db_status === 'MEASURED' ? '真实数据库评测已完成' : '暂无真实数据库评测报告'}/>
    </Card>
  </Page>
}

const traceLatencyLabels = {
  plan_ms: '语义理解与计划生成',
  compile_ms: 'SQL 生成',
  guardrail: '安全围栏检查',
  explain: '数据库查询成本预估',
  db_execution: '数据库执行',
  result_validation: '结果校验',
  end_to_end_ms: '端到端总耗时',
}

function TracePage({mode, last}) {
  const latency = last?.latency ?? {}
  const planCheck = last?.trace?.findLast(entry => ['validate_query_plan', 'validate_repaired_plan', 'build_query_plan'].includes(entry.step))
  const planStatus = last?.status === 'needs_clarification' ? '待澄清'
    : last?.status === 'unsupported' ? '超出支持范围'
    : planCheck?.status === 'failed' ? '未通过'
    : last?.query_plan ? '已生成' : null
  const costBlocked = last?.guardrail?.db_explain_estimate != null
  const guardStatus = costBlocked || last?.guardrail?.allowed === false ? '已拦截'
    : last?.guardrail?.allowed === true ? '通过' : null
  const steps = [
    ['用户提问', last && '已接收'],
    ['语义匹配', last?.trace?.some(entry => entry.step === 'retrieve_semantic_context' && entry.status === 'success') && '已完成'],
    ['查询计划', planStatus],
    ['SQL 生成', last?.sql ? '已生成' : last?.guardrail && '生成失败'],
    ['安全围栏', guardStatus],
    ['数据库执行', latency.db_execution != null ? '已完成' : last?.status === 'execution_error' && '执行失败'],
    ['结果校验', last?.result_validation && (last.result_validation.allowed ? '通过' : '已拦截')],
    ['营销分析', '独立运行'],
  ]
  return <Page title="执行追踪与安全围栏" desc="查看智能问数的执行过程、安全检查和耗时" mode={mode}>
    <div className="trace-flow" aria-label="查询执行流程">{steps.map(([label, status], index) => <React.Fragment key={label}>
      <div><span>{index + 1}</span><strong>{label}</strong><small>{status || '待执行'}</small></div>
      {index < steps.length - 1 && <b aria-hidden="true">→</b>}
    </React.Fragment>)}</div>
    <div className="two-col">
      <Card title="安全围栏检查">
        <Guardrail data={last?.guardrail} result={last?.result_validation} localized/>
        {costBlocked && <p role="status">预计扫描行数超过安全上限，查询已拦截。</p>}
      </Card>
      <Card title="各阶段耗时">
        {last ? <>
          <dl className="profile-fields">{Object.entries(traceLatencyLabels).map(([key, label]) => <div key={key}>
            <dt>{label}</dt><dd>{latency[key] == null ? '—' : `${latency[key]} 毫秒`}</dd>
          </div>)}</dl>
          <details><summary>查看原始耗时数据 <ChevronDown size={14}/></summary><pre>{JSON.stringify(latency, null, 2)}</pre></details>
        </> : <Empty text="在智能问数提交问题后，这里会显示耗时。"/>}
      </Card>
    </div>
  </Page>
}
function Card({title,children}) {return <section className="card"><h3>{title}</h3>{children}</section>}
function Page({title,desc,mode,children}) {return <main className="page"><div className="page-title"><div><h1>{title}</h1><p>{desc}</p></div><Badge mode={mode}/></div>{children}</main>}

export function App() {
  const [active, setActive] = useState('智能问数')
  const [visited, setVisited] = useState(['智能问数'])
  const [mode, setMode] = useState('DEMO / DRY RUN')
  const [profilePeriod, setProfilePeriod] = useState(null)
  const [last, setLast] = useState(null)
  useEffect(() => {
    api('/api/health').then(result => {
      setMode(result.mode)
      setProfilePeriod(result.customer_profile_period)
    }).catch(() => {})
  }, [])

  function navigate(name) {
    setVisited(previous => previous.includes(name) ? previous : [...previous, name])
    setActive(name)
  }

  const pages = {
    '智能问数': <ChatPage mode={mode} setLast={setLast}/>,
    '智能圈客': <SegmentPage mode={mode}/>,
    'Customer 360': <CustomerPage mode={mode} availablePeriod={profilePeriod}/>,
    '营销洞察': <OpportunityPage mode={mode}/>,
    '取数评测': <BenchmarkPage mode={mode}/>,
    '执行追踪与安全围栏': <TracePage mode={mode} last={last}/>,
  }

  return <div className="shell">
    <nav className="sidebar">
      <div className="brand"><ShieldCheck/><div><strong>TRUSTED AI</strong><span>营销数据智能体</span></div></div>
      {nav.map(([name, Icon]) => <button key={name} className={active === name ? 'active' : ''}
        aria-current={active === name ? 'page' : undefined} onClick={() => navigate(name)}>
        <Icon size={18}/>{name}
      </button>)}
      <div className="side-foot"><ShieldCheck size={18}/><div><strong>安全边界已启用</strong><span>Guardrail Mandatory</span></div></div>
    </nav>
    {visited.map(name => <div key={name} hidden={active !== name} style={active === name ? {display: 'contents'} : undefined}>
      {pages[name]}
    </div>)}
  </div>
}

const root=typeof document==='undefined' ? null : document.getElementById('root'); if(root) createRoot(root).render(<App/>)
