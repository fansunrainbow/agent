import React, {useEffect, useId, useRef, useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, BarChart3, Bot, ChevronDown, CircleUserRound, Database, GitBranch, LayoutDashboard, Search, Send, ShieldCheck, Target} from 'lucide-react'
import './styles.css'

const nav = [
  ['智能问数', Bot], ['Customer 360', CircleUserRound],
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

const filterOperators = {
  eq: '等于', neq: '不等于', gt: '大于', gte: '大于或等于', lt: '小于', lte: '小于或等于',
  in: '属于', not_in: '不属于', between: '介于', contains: '包含', starts_with: '开头是',
  ends_with: '结尾是', exists: '存在', not_exists: '不存在', is_null: '为空', is_not_null: '不为空',
}
const filterGroups = {and: '同时满足', or: '满足任一条件', not: '排除以下条件'}
const filterValues = {
  gender: {female: '女', male: '男', unknown: '未知', other: '其他', 5000001: '未知', 5000002: '男', 5000003: '女', 5000005: '其他'},
  customer_level: {diamond: '钻石', platinum: '白金', gold: '金卡', silver: '银卡', standard: '普通', 1000001: '钻石', 1000002: '白金', 1000003: '金卡', 1000004: '银卡'},
  customer_status: {normal: '正常', closed: '销户', dormant_confirmed: '休眠已确认', 2000001: '正常', 2000004: '销户', 2000005: '休眠已确认'},
}

function FilterList({filters}) {
  return <ul className="plan-filter-list">
    {filters.map((filter, index) => <li key={filter.id ?? index}>
      {filter.conditions ? <>
        <strong>{filterGroups[filter.logic] ?? filter.logic}</strong>
        <FilterList filters={filter.conditions}/>
      </> : <>
        <strong>{resultLabels[filter.target] ?? filter.target}</strong>{' '}
        {filterOperators[filter.operator] ?? filter.operator}
        {filter.value != null && <> {(Array.isArray(filter.value) ? filter.value : [filter.value])
          .map(value => filterValues[filter.target]?.[value] ?? formatResultValue(value)).join('、')}</>}
      </>}
    </li>)}
  </ul>
}

function PlanCard({plan}) {
  const [filtersOpen, setFiltersOpen] = useState(false)
  const filtersId = useId()
  if (!plan) return <Empty text="提交问题后，这里会显示理解结果和查询计划。"/>
  const filters = plan.filters ?? []
  const items = [
    ['查询意图', plan.intent],
    ['分析对象', plan.subject],
    ['业务指标', plan.metrics?.join(', ') || '—'],
    ['分析维度', plan.dimensions?.join(', ') || '—'],
    ['筛选条件', `${filters.length} 条`],
    ['统计期间', plan.time_range ? JSON.stringify(plan.time_range) : '—'],
    ['排序方式', plan.order_by?.length ? JSON.stringify(plan.order_by) : '—'],
    ['返回上限', plan.limit ?? '—'],
  ]
  return <div>
    <div className="plan-grid">
      {items.map(([label, value]) => label === '筛选条件' && filters.length > 0
        ? <button key={label} type="button" className="plan-item plan-filter-toggle"
            aria-label={`${label} ${value}`} aria-expanded={filtersOpen} aria-controls={filtersId}
            onClick={() => setFiltersOpen(open => !open)}>
            <div><span>{label}</span><strong>{value}</strong></div>
            <ChevronDown size={16} aria-hidden="true"/>
          </button>
        : <div className="plan-item" key={label}><span>{label}</span><strong>{value}</strong></div>)}
    </div>
    {filters.length > 0 && <div id={filtersId} className="plan-filter-panel" hidden={!filtersOpen}>
      <FilterList filters={filters}/>
    </div>}
    <details><summary>查看原始 JSON <ChevronDown size={14}/></summary><pre>{JSON.stringify(plan,null,2)}</pre></details>
  </div>
}

const guardLabels = {Schema:'表和字段', Security:'SQL 安全', Join:'表关联', Cost:'查询成本', Parameters:'参数校验', Result:'结果检查'}
const guardStatuses = {PASS:'通过', WARN:'有提示', BLOCK:'已拦截', WAIT:'待检查'}

function Guardrail({data, result, localized=false, hidePass=false}) {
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
    return <div key={name}><span>{localized ? guardLabels[name] : name}</span>{(!hidePass || state !== 'PASS') && <State value={state} label={localized ? guardStatuses[state] : state}/>}</div>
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
    <section className="chat"><div className="page-title"><div><h1>智能问数</h1></div><Badge mode={current?.mode || mode}/></div>
      <div className="messages" ref={messageList} role="log" aria-label="问数对话">{messages.length===0?<div className="welcome"><div className="botmark"><Bot/></div><h2>今天想了解什么业务问题？</h2><p>输入问题后，查询结果会显示在这里。</p></div>:messages.map((m,i)=><div key={i} className={`bubble ${m.role}${m.response?.status==='success'?' with-answer':''}`}>{m.response?<QueryAnswer response={m.response}/>:<span>{m.text}</span>}</div>)}</div>
      <div className="composer"><textarea aria-label="输入问题" value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();submit()}}}/><button onClick={submit} disabled={loading || !query.trim()}><Send size={18}/>{loading?'处理中':'发送'}</button></div>
    </section>
    <aside className="inspector" aria-label="查询执行详情">
      <div className="eyebrow">查询执行详情</div>
      <h3>问题理解与查询计划</h3><PlanCard key={current?.query_id} plan={current?.query_plan}/>
      <h3>生成的 SQL</h3><pre className="sql">{current?.sql || '等待生成'}</pre>
      <h3>绑定参数</h3><pre>{JSON.stringify(current?.params || {},null,2)}</pre>
      <h3>安全检查</h3><Guardrail data={current?.guardrail} result={current?.result_validation} localized/>
      <h3>查询结果</h3><pre>{JSON.stringify(current?.result ?? null,null,2)}</pre>
      <h3>结果校验</h3><pre>{JSON.stringify(current?.result_validation ?? null,null,2)}</pre>
      <div className="latency">数据库执行 / 总耗时 <strong>{current?.latency?.db_execution ?? '—'} / {current?.latency?.end_to_end_ms ?? '—'} 毫秒</strong></div>
    </aside>
  </div>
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
  return <Page title="Customer 360" mode={mode}>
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

  return <Page title="营销洞察" mode={mode}>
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

const benchmarkFailureLabels = {
  SEMANTIC_ERROR: '未生成可执行计划', ENTITY_RESOLUTION_ERROR: '实体识别失败', TIME_PARSE_ERROR: '时间识别失败',
  PLAN_ERROR: '查询计划未通过校验', SQL_COMPILE_ERROR: 'SQL 生成失败', COST_BLOCK: '查询成本超限',
  GUARDRAIL_BLOCK: '查询被安全围栏拦截', TIMEOUT: '查询超时', RESULT_VALIDATION_ERROR: '结果未通过校验',
  DB_EXECUTION_ERROR: '数据库执行失败', RESULT_MISMATCH: '返回结果与参考答案不一致', RANKING_MISMATCH: '排名与参考答案不一致',
  GOLD_ERROR: '评测比较失败',
}
const benchmarkPercent = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 2})
const benchmarkSpecialties = {
  semantic: '语义理解正确率',
  sql_dry_run: 'SQL 试运行通过率',
  end_to_end: '端到端运行通过率',
  guardrail: '安全围栏测试通过率',
  stability: '输出稳定率',
}

function LiveBenchmarkCard({mode}) {
  const [run, setRun] = useState(null)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')
  const running = run?.status === 'running'
  const latest = run?.latest

  useEffect(() => {
    let cancelled = false
    let timer
    async function refresh() {
      try {
        const status = await api('/api/benchmark/run')
        if (cancelled) return
        setRun(status)
        setError('')
        if (status.status === 'running') timer = setTimeout(refresh, 1500)
      } catch {
        if (cancelled) return
        setError('暂时无法获取评测进度，正在重试。')
        timer = setTimeout(refresh, 3000)
      }
    }
    timer = setTimeout(refresh, running ? 1500 : 0)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [running])

  async function start() {
    if (starting || running || mode !== 'REAL_DB') return
    setStarting(true)
    setError('')
    try {
      setRun(await api('/api/benchmark/run', {method: 'POST'}))
    } catch {
      setError('未能启动评测，请重试。')
    } finally {
      setStarting(false)
    }
  }

  return <>
  <Card title="真实数据库执行准确率">
    <div className="benchmark-tools">
      <p>根据当前评测题库中的题目，在 MySQL 和 Agent 上进行验证计算。</p>
      <button className="primary" type="button" onClick={start} disabled={mode !== 'REAL_DB' || starting || running || !run}>
        {running || starting ? '评测中…' : latest ? '重新评测' : '开始评测'}
      </button>
    </div>
    {running && <div className="benchmark-progress">
      <p role="status">{run.phase === 'specialties' ? '取数题已完成，正在运行专项评测…' : `已完成 ${run.completed} / ${run.total} 题`}</p>
      <progress aria-label="评测进度" value={run.completed} max={run.total}/>
    </div>}
    {(error || run?.status === 'failed') && <p role="alert">{error || run.message}</p>}
    {mode !== 'REAL_DB' && <p>连接只读 MySQL 后即可开始评测。</p>}
    {latest ? <>
      <p className="benchmark-score"><strong>{benchmarkPercent.format(latest.accuracy)}</strong> {latest.correct_cases} / {latest.total_cases} 题通过</p>
      <p className="profile-period">最近完成 {new Date(latest.completed_at).toLocaleString('zh-CN')} · 用时 {profileAmount.format(latest.duration_ms / 1000)} 秒</p>
      {latest.failures.length > 0 && <details>
        <summary>查看 {latest.failures.length} 道失败题目 <ChevronDown size={14}/></summary>
        <ul className="benchmark-failures">{latest.failures.map(item => <li key={item.case_id}>
          <span>{item.query}</span><small>{benchmarkFailureLabels[item.failure_type] ?? '评测失败'}</small>
        </li>)}</ul>
      </details>}
    </> : !running && <Empty text="暂无真实数据库评测报告"/>}
  </Card>
    <h2 className="benchmark-specialty-title">本轮专项评测</h2>
    {running && latest?.specialties && <p className="profile-period">评测进行中，下方显示上一轮专项结果。</p>}
    <div className="metric-grid">{Object.entries(benchmarkSpecialties).map(([key, label]) => {
      const score = latest?.specialties?.[key]
      return <div className="metric" key={key}>
        <span>{label}</span>
        <strong>{score?.rate == null ? '—' : benchmarkPercent.format(score.rate)}</strong>
        {score?.rate != null && <i style={{width: `${score.rate * 100}%`}}/>}
      </div>
    })}</div>
    {!latest?.specialties && !running && <p className="profile-period">完成一轮评测后显示专项结果。</p>}
  </>
}

function BenchmarkPage({mode}) {
  return <Page title="取数评测" mode={mode}>
    <LiveBenchmarkCard mode={mode}/>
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
  const costBlocked = last?.guardrail?.db_explain_estimate != null
  const steps = [
    '用户提问', '语义匹配', '查询计划', 'SQL 生成', '安全围栏', '数据库执行', '结果校验', '营销分析',
  ]
  return <Page title="执行追踪与安全围栏" mode={mode}>
    <div className="trace-flow" aria-label="查询执行流程">{steps.map((label, index) => <React.Fragment key={label}>
      <div><span>{index + 1}</span><strong>{label}</strong></div>
      {index < steps.length - 1 && <b aria-hidden="true">→</b>}
    </React.Fragment>)}</div>
    <div className="two-col">
      <Card title="安全围栏检查">
        <Guardrail data={last?.guardrail} result={last?.result_validation} localized hidePass/>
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
function Page({title,mode,children}) {return <main className="page"><div className="page-title"><h1>{title}</h1><Badge mode={mode}/></div>{children}</main>}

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
