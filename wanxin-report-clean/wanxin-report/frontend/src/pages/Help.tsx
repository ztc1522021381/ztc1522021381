// 使用帮助：一页式静态说明，按当前身份高亮对应一节，不请求接口。
import type { ReactNode } from 'react';
import { BookOpen, MessageSquare, PlayCircle } from 'lucide-react';
import { useApp } from '../app-context';
import { CUTOFF, DATA_START } from './daily/dates';
import { Badge, Button, Card, ModeBadge, PageHeader, PartialBadge, StatusBadge, cx } from '../ui';

function Section({ title, children, highlight }: { title: string; children: ReactNode; highlight?: boolean }) {
  return (
    <Card title={title} className={highlight ? 'ring-1 ring-accent' : undefined} actions={highlight ? <Badge tone="info">与你当前身份相关</Badge> : undefined}>
      <div className="flex min-w-0 flex-col gap-2 text-body text-ink break-words">{children}</div>
    </Card>
  );
}

const ROLES: Array<{ key: string; role: string; name: string; can: string }> = [
  { key: 'line_a', role: 'filler', name: 'A 线填报员', can: '填报、修改、提交本线日报；看本线审核状态、退回意见、公开制度。' },
  { key: 'line_b', role: 'filler', name: 'B 线填报员', can: '填报、修改、提交本线日报；看本线审核状态、退回意见、公开制度。' },
  { key: 'supervisor', role: 'supervisor', name: '生产主管', can: '看两线日报、审核、退回；预览和签发周报月报；查看办理记录、审计、备份、清洗报告。' },
  { key: 'manager', role: 'manager', name: '管理人员', can: '只看已签发的正式周报月报与公开制度。' },
];

const TRACE_STEPS = ['核对登录身份', '检查可疑指令', '弄清要办什么', '系统计算或查制度', '按权限筛选', '组织回答', '记入审计'];

export default function Help() {
  const { role, identity, go, openTour } = useApp();
  const isFiller = role === 'filler';
  const isSup = role === 'supervisor';
  const isMgr = role === 'manager';

  return (
    <div className="flex min-w-0 flex-col gap-4">
      <PageHeader title="使用帮助" desc="一页看懂怎么用。与你当前身份相关的部分已用蓝框标出，其余内容也都可以看。" />

      <Section title="这个工具能做什么">
        <p className="m-0">
          万新电气生产运营报表工作台：填报员用对话或表单补报每天的生产日报，生产主管审核日报、预览并签发周报月报，管理人员回查已签发的正式报表。所有数字由系统按制度计算，每一次办理都会留下记录。
        </p>
      </Section>

      <Section title="5 分钟上手三步">
        <ol className="m-0 flex list-decimal flex-col gap-2 pl-5 marker:text-ink-3">
          <li>选身份：在身份选择页点一个身份卡片即可进入，无需口令。</li>
          <li>在工作台点示例或直接说话：每个身份都有 3 个一键示例，也可以直接用中文提问或办事。</li>
          <li>看结果与执行轨迹：每条回复下可展开「执行轨迹（7 步）」；需要办理时，核对预览后点「确认」。</li>
        </ol>
        <div className="flex flex-wrap gap-2">
          <Button icon={<PlayCircle size={16} aria-hidden />} onClick={openTour}>
            重新看一遍导览
          </Button>
          <Button variant="primary" icon={<MessageSquare size={16} aria-hidden />} onClick={() => go('workbench')}>
            去工作台
          </Button>
        </div>
      </Section>

      <Section title="四个身份分别能做什么" highlight>
        <div className="grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2">
          {ROLES.map((r) => {
            const mine = r.key === identity.identity_id || (r.role === role && r.role !== 'filler');
            return (
              <div key={r.key} className={cx('min-w-0 rounded-control border p-3', mine ? 'border-accent bg-accent-soft' : 'border-line bg-surface-alt')}>
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{r.name}</span>
                  {mine ? <Badge tone="info">当前身份</Badge> : null}
                </div>
                <div className="text-body text-ink-2">{r.can}</div>
              </div>
            );
          })}
        </div>
      </Section>

      <Section title="评委如何切换身份">
        <p className="m-0">
          点右上角的身份按钮，选另一个身份即可，无需口令；切换后对话与待确认的操作会清空，页面按新身份刷新。也可以点「退出」回到身份选择页。
        </p>
      </Section>

      <Section title="常用操作怎么做" highlight>
        <ul className="m-0 flex flex-col gap-2 pl-6">
          <li className={cx(isFiller && 'font-semibold')}>
            补报日报：在工作台对话里说「补报 12 月 2 日的生产情况」，按追问逐项回答，核对草稿预览后点「确认提交」。被退回的日报改好后可修订重提。
          </li>
          <li className={cx(isSup && 'font-semibold')}>主管审核：进入「日报」，打开待审的日报，点「通过」或「退回」；退回时必须写理由。</li>
          <li className={cx(isSup && 'font-semibold')}>
            看周报月报并签发：进入「报表预览与签发」，选周期和范围后预览，点「签发为正式版」，在确认弹窗里核对后点确认。
          </li>
          <li className={cx(isMgr && 'font-semibold')}>管理人员回查：进入「正式报表」，查看已签发的正式周报月报。</li>
          <li>问制度：在对话里问「计划完成率的口径是什么？」，回答会带上制度编号、版本和条款号；也可以到「制度」页查原文。</li>
        </ul>
      </Section>

      <Section title="看懂页面上的标记">
        <dl className="m-0 grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-[auto_1fr]">
          <dt className="font-semibold text-ink-2">服务灯</dt>
          <dd className="m-0 min-w-0">顶栏的服务灯：绿色表示服务正常，红色表示连不上本机服务。</dd>

          <dt className="font-semibold text-ink-2">模型灯</dt>
          <dd className="m-0 flex min-w-0 flex-col gap-1">
            <span className="flex flex-wrap items-center gap-2">
              <ModeBadge mode="live" /> 正在使用真实模型生成回答。
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <ModeBadge mode="mock" /> 不连接外部模型，用固定句式回答，适合断网时查看。
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <ModeBadge mode="fallback" /> 模型暂不可用，自动改按规则回答，数字不受影响。
            </span>
          </dd>

          <dt className="font-semibold text-ink-2">部分数据</dt>
          <dd className="m-0 flex min-w-0 flex-wrap items-center gap-2">
            <PartialBadge /> 本期还有日报未报或未通过审核，汇总只含已审核通过的部分。
          </dd>

          <dt className="font-semibold text-ink-2">预览与正式版</dt>
          <dd className="m-0 flex min-w-0 flex-col gap-1">
            <span className="flex flex-wrap items-center gap-2">
              <Badge tone="warning">预览，未签发</Badge> 当前算出来的结果，还没有签发，数字可能随日报审核而变化。
            </span>
            <span className="flex flex-wrap items-center gap-2">
              <Badge tone="success">正式版 v1</Badge> 已签发的正式报表，内容固定不变；再次签发会生成新版本（v2、v3…）。
            </span>
          </dd>

          <dt className="font-semibold text-ink-2">日报状态</dt>
          <dd className="m-0 flex min-w-0 flex-wrap items-center gap-2">
            {(['draft', 'submitted', 'returned', 'approved', 'missing'] as const).map((s) => (
              <StatusBadge key={s} status={s} />
            ))}
          </dd>

          <dt className="font-semibold text-ink-2">执行轨迹（7 步）</dt>
          <dd className="m-0 min-w-0">
            <ol className="m-0 flex flex-col gap-1 pl-6">
              {TRACE_STEPS.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
            <div className="mt-1 text-caption text-ink-2">每条回复下都可以展开，看系统每一步做了什么、引用了哪些制度条款。</div>
          </dd>
        </dl>
      </Section>

      <Section title="被拦截了怎么办">
        <p className="m-0">
          越权操作（例如填报员查看另一条产线、调用无权的功能）和可疑指令会被拦截，业务数据不会改变，并会留下记录。页面会告诉你发生了什么和下一步怎么做，按提示切换到有权限的身份即可。
        </p>
      </Section>

      <Section title="常见问题">
        <ul className="m-0 flex flex-col gap-2 pl-6">
          <li>登录 8 小时后会自动退出，需要重新进入。</li>
          <li>统计截止日为 {CUTOFF}，数据自 {DATA_START} 起。</li>
          <li>所有数字（数量、完成率、合格率）全部由系统计算，不由模型生成。</li>
          <li>断网也能用：模型不可用时自动切换为规则模式，日报、审核、报表照常办理。</li>
        </ul>
        <div>
          <Button size="sm" variant="ghost" icon={<BookOpen size={12} aria-hidden />} onClick={() => go('kb')}>
            去看制度原文
          </Button>
        </div>
      </Section>
    </div>
  );
}
