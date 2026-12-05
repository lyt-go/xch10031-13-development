<template>
  <section class="page" data-module="duty-backfill">
    <header class="page-head">
      <div>
        <h2>值守批量补班</h2>
        <p class="page-desc">
          按「塔台编号 + 值班日期 + 班次时段」逐处核对缺班，选中多处后一次提交给巡护队；
          每个塔台单独生成值守凭条，同一塔台同一日期同一班段只认先到的一组。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/duty_watch">返回值守记录</RouterLink>
        <button class="btn" data-testid="refresh" type="button" :disabled="loading" @click="refreshAll">
          刷新
        </button>
      </div>
    </header>

    <div class="tab-bar">
      <button
        class="btn"
        :class="{ active: tab === 'select' }"
        data-testid="tab-select"
        type="button"
        @click="tab = 'select'"
      >
        缺班选办
      </button>
      <button
        class="btn"
        :class="{ active: tab === 'receipts' }"
        data-testid="tab-receipts"
        type="button"
        @click="tab = 'receipts'"
      >
        批次回执与签到
      </button>
    </div>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="notice" class="hint-text" role="status">{{ notice }}</p>

    <!-- 缺班选办 -->
    <section v-if="tab === 'select'">
      <form class="board-toolbar" @submit.prevent="submitSelection">
        <label>
          <span>提交班组（班长）</span>
          <input v-model="squad" data-testid="squad" placeholder="例如 松岭一班" />
        </label>
        <label>
          <span>批次号（重交沿用原号）</span>
          <input v-model="batchNo" data-testid="batch-no" />
        </label>
        <label>
          <span>本批默认替补队伍</span>
          <input
            v-model="defaultTeam"
            data-testid="default-team"
            placeholder="例如 PATR-0003 松岭巡护队"
            @change="applyDefaultTeam"
          />
        </label>
        <button class="btn primary" data-testid="submit-batch" type="submit" :disabled="submitting">
          {{ submitting ? '提交中…' : `提交所选缺班（${selectedIds.length}）` }}
        </button>
        <button class="btn ghost" data-testid="clear-selection" type="button" @click="clearSelection">
          清空选择
        </button>
      </form>

      <div class="selection-summary">
        <span class="slot-note">已选 {{ selectedIds.length }} 处；核对键：塔台编号 + 值班日期 + 班次时段</span>
        <span v-for="item in selectedQueue" :key="item.值班日志编号" class="selection-chip">
          {{ item.塔台编号 }} · {{ item.值班日期 }} · {{ item.班次时段 }}
        </span>
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>选择</th>
              <th>塔台编号</th>
              <th>值班日期</th>
              <th>班次时段</th>
              <th>缺班说明</th>
              <th>凭条占用</th>
              <th>替补队伍</th>
              <th>替补人员</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="item in queue"
              :key="item.值班日志编号"
              :data-testid="`queue-${item.值班日志编号}`"
              :data-slot="`${item.塔台编号}|${item.值班日期}|${item.班次时段}`"
            >
              <td>
                <input
                  type="checkbox"
                  :data-testid="`select-${item.值班日志编号}`"
                  :checked="selectedIds.includes(item.值班日志编号)"
                  :disabled="!item.可领取"
                  @change="toggle(item)"
                />
              </td>
              <td>{{ item.塔台编号 }}</td>
              <td>{{ item.值班日期 }}</td>
              <td>{{ item.班次时段 }}</td>
              <td>{{ item.异常情况 }}（{{ item.status }}）</td>
              <td>
                <span v-if="item.可领取" class="result-tag result-可签到">可领取</span>
                <span v-else class="result-tag result-冲突">
                  {{ item.持条班组 }}已领 {{ item.凭条号 }}
                </span>
              </td>
              <td>
                <input
                  v-if="selectedIds.includes(item.值班日志编号)"
                  v-model="teams[item.值班日志编号]"
                  :data-testid="`team-${item.值班日志编号}`"
                  placeholder="替补队伍"
                />
                <span v-else>{{ item.替补队伍 || '—' }}</span>
              </td>
              <td>
                <input
                  v-if="selectedIds.includes(item.值班日志编号)"
                  v-model="persons[item.值班日志编号]"
                  :data-testid="`person-${item.值班日志编号}`"
                  placeholder="替补人员（可空）"
                />
                <span v-else>—</span>
              </td>
            </tr>
            <tr v-if="!queue.length">
              <td colspan="8" class="empty-state">当前没有待补班的缺班记录</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="lastBatch" class="result-panel" data-testid="batch-result">
        <h3>批次 {{ lastBatch.批次号 }} · {{ lastBatch.status }}</h3>
        <p class="slot-note">
          {{ lastBatch.message || `共 ${lastBatch.项数} 处，已办理 ${lastBatch.已办理数} 处，冲突 ${lastBatch.冲突数} 处` }}
        </p>
        <p v-if="lastBatch.status === '部分办理'" class="hint-text">
          部分已办理：已生成凭条的塔台保持原队伍，未办理的塔台可换组重新提交；
          用同一批次号重交只会按首次结果返回，不会改变已领塔台的队伍。
        </p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>塔台编号</th>
                <th>值班日期</th>
                <th>班次时段</th>
                <th>替补队伍</th>
                <th>结果</th>
                <th>凭条号 / 班号</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in lastBatch.items"
                :key="item.值班日志编号"
                :data-testid="`result-${item.值班日志编号}`"
                :data-result="item.结果"
              >
                <td>{{ item.塔台编号 }}</td>
                <td>{{ item.值班日期 }}</td>
                <td>{{ item.班次时段 }}</td>
                <td>{{ item.替补队伍 || '—' }}</td>
                <td><span class="result-tag" :class="`result-${item.结果}`">{{ item.结果 }}</span></td>
                <td>
                  <span v-if="item.凭条号" class="slip-no">{{ item.凭条号 }}</span>
                  <span v-if="item.班号" class="slot-note"> / {{ item.班号 }}</span>
                  <span v-else>—</span>
                </td>
                <td>{{ item.说明 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="page-actions">
          <button class="btn" data-testid="reload-batch" type="button" @click="openBatch(lastBatch.批次号, 'select')">
            查回逐塔结果
          </button>
          <button class="btn" data-testid="goto-receipts" type="button" @click="goReceipts">
            查看本批凭条
          </button>
        </div>
      </div>
    </section>

    <!-- 批次回执与签到 -->
    <section v-else>
      <form class="board-toolbar" @submit.prevent="openBatch(activeBatchNo, 'receipts')">
        <label>
          <span>批次号</span>
          <input v-model="activeBatchNo" data-testid="batch-lookup" placeholder="输入批次号，或从离线草稿恢复" />
        </label>
        <button class="btn" data-testid="open-batch" type="submit">打开原批次</button>
        <button class="btn ghost" data-testid="restore-draft" type="button" @click="restoreDraft">
          恢复本机草稿
        </button>
      </form>

      <div v-if="openedBatch" data-testid="batch-detail">
        <p class="slot-note">
          批次 {{ openedBatch.批次号 }} · 提交班组 {{ openedBatch.提交班组 }} ·
          {{ openedBatch.status }} · {{ openedBatch.提交时间 }}
        </p>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>塔台编号</th>
                <th>值班日期</th>
                <th>班次时段</th>
                <th>替补队伍</th>
                <th>凭条状态</th>
                <th>值守凭条</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in openedBatch.items"
                :key="item.值班日志编号"
                :data-testid="`batch-item-${item.值班日志编号}`"
                :data-slip-status="item.凭条状态"
              >
                <td>{{ item.塔台编号 }}</td>
                <td>{{ item.值班日期 }}</td>
                <td>{{ item.班次时段 }}</td>
                <td>{{ item.替补队伍 || '—' }}</td>
                <td><span class="result-tag" :class="`result-${item.凭条状态}`">{{ item.凭条状态 }}</span></td>
                <td>
                  <span v-if="item.凭条号" class="slip-no">{{ item.凭条号 }}</span>
                  <span v-else class="slot-note">{{ item.说明 }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <h3 class="section-title">逐塔值守凭条 · 队员签到</h3>
        <p class="slot-note">
          巡护队从逐塔回执领取凭条，队员按凭条上的班号签到，值守记录随后按实际领到的班号确认补位。
        </p>
        <div v-if="!openedBatch.receipts.length" class="empty-state">本批次没有生成有效值守凭条</div>
        <article
          v-for="receipt in openedBatch.receipts"
          :key="receipt.凭条号"
          class="slip-card"
          :data-testid="`receipt-${receipt.值班日志编号}`"
        >
          <div class="slip-no">{{ receipt.凭条号 }} · 班号 {{ receipt.班号 }}</div>
          <div class="slip-fields">
            <span>塔台 {{ receipt.塔台编号 }}</span>
            <span>日期 {{ receipt.值班日期 }}</span>
            <span>班段 {{ receipt.班次时段 }}</span>
            <span>替补队伍 {{ receipt.替补队伍 }}</span>
            <span>状态 {{ receipt.status }}</span>
            <span v-if="receipt.签到队员">签到 {{ receipt.签到队员 }}（{{ receipt.签到时间 }}）</span>
          </div>
          <div v-if="receipt.status === '待签到'" class="page-actions">
            <label class="create-field">
              <span>签到队员</span>
              <input v-model="checkInMembers[receipt.凭条号]" :data-testid="`checkin-member-${receipt.值班日志编号}`" placeholder="队员姓名" />
            </label>
            <button
              class="btn primary"
              :data-testid="`checkin-${receipt.值班日志编号}`"
              type="button"
              @click="signReceipt(receipt)"
            >
              按班号签到
            </button>
          </div>
          <p v-else class="slot-note">凭条已签到，值守记录已按班号 {{ receipt.班号 }} 确认补位。</p>
        </article>
      </div>
      <p v-else class="empty-state">输入批次号打开原单，查看哪处还能领取塔台签到凭条。</p>

      <h3 class="section-title">最近批次</h3>
      <div class="batch-list">
        <div v-for="batch in batches" :key="batch.批次号" class="batch-row">
          <span>{{ batch.批次号 }}</span>
          <span>{{ batch.提交班组 }}</span>
          <span>{{ batch.status }}</span>
          <span>办理 {{ batch.已办理数 }}</span>
          <span>冲突 {{ batch.冲突数 }}</span>
          <button class="link" type="button" @click="openBatch(batch.批次号, 'receipts')">打开</button>
        </div>
        <div v-if="!batches.length" class="empty-state">还没有提交过补班批次</div>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  checkInReceipt,
  loadBatch,
  loadQueue,
  submitBackfillBatch,
  type BatchView,
  type QueueItem,
  type Receipt,
} from '@/api/backfill-service'

type BatchSummary = {
  批次号: string
  提交班组: string
  status: string
  已办理数: number
  冲突数: number
}

const DRAFT_KEY = 'duty-backfill-draft'

const tab = ref<'select' | 'receipts'>('select')
const loading = ref(false)
const submitting = ref(false)
const errorMessage = ref('')
const notice = ref('')
const queue = ref<QueueItem[]>([])
const batches = ref<BatchSummary[]>([])
const squad = ref('')
const batchNo = ref(newBatchNo())
const defaultTeam = ref('')
const selectedIds = ref<number[]>([])
const teams = ref<Record<number, string>>({})
const persons = ref<Record<number, string>>({})
const lastBatch = ref<BatchView | null>(null)
const activeBatchNo = ref('')
const openedBatch = ref<BatchView | null>(null)
const checkInMembers = ref<Record<string, string>>({})

const selectedQueue = computed(() =>
  queue.value.filter((item) => selectedIds.value.includes(item.值班日志编号)),
)

function newBatchNo(): string {
  const now = new Date()
  const date = [now.getFullYear(), pad(now.getMonth() + 1), pad(now.getDate())].join('')
  const time = [pad(now.getHours()), pad(now.getMinutes()), pad(now.getSeconds())].join('')
  return `BF-${date}-${time}`
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

function toggle(item: QueueItem) {
  if (!item.可领取) return
  if (selectedIds.value.includes(item.值班日志编号)) {
    selectedIds.value = selectedIds.value.filter((id) => id !== item.值班日志编号)
  } else {
    selectedIds.value = [...selectedIds.value, item.值班日志编号]
    if (defaultTeam.value && !teams.value[item.值班日志编号]) {
      teams.value[item.值班日志编号] = defaultTeam.value
    }
  }
  persistDraft()
}

function applyDefaultTeam() {
  selectedIds.value.forEach((id) => {
    if (!teams.value[id]) teams.value[id] = defaultTeam.value
  })
  persistDraft()
}

function clearSelection() {
  selectedIds.value = []
  persistDraft()
}

function persistDraft() {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({
      squad: squad.value,
      batchNo: batchNo.value,
      defaultTeam: defaultTeam.value,
      selectedIds: selectedIds.value,
      teams: teams.value,
      persons: persons.value,
    }))
  } catch {
    // 本机存储不可用时不影响提交，只是不能断网重开草稿。
  }
}

function restoreDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) {
      notice.value = '本机没有保存的补班草稿'
      return
    }
    const draft = JSON.parse(raw)
    squad.value = draft.squad ?? squad.value
    batchNo.value = draft.batchNo ?? batchNo.value
    defaultTeam.value = draft.defaultTeam ?? defaultTeam.value
    selectedIds.value = Array.isArray(draft.selectedIds) ? draft.selectedIds : []
    teams.value = draft.teams ?? {}
    persons.value = draft.persons ?? {}
    notice.value = '已恢复本机补班草稿；提交时用原批次号重交不会改变已领塔台的队伍'
  } catch {
    notice.value = '补班草稿无法解析'
  }
}

async function refreshAll() {
  loading.value = true
  errorMessage.value = ''
  try {
    await loadQueueIntoState()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '缺班队列读取失败'
  } finally {
    loading.value = false
  }
}

async function loadQueueIntoState() {
  const payload = await loadQueue()
  queue.value = payload.items
  selectedIds.value = selectedIds.value.filter((id) =>
    queue.value.some((item) => item.值班日志编号 === id && item.可领取),
  )
}

async function submitSelection() {
  errorMessage.value = ''
  notice.value = ''
  if (!squad.value.trim()) {
    errorMessage.value = '请填写提交班组'
    return
  }
  if (!batchNo.value.trim()) {
    errorMessage.value = '请填写批次号'
    return
  }
  if (!selectedIds.value.length) {
    errorMessage.value = '请至少选择一处塔台缺班'
    return
  }
  const missingTeam = selectedIds.value.filter((id) => !(teams.value[id] ?? '').trim())
  if (missingTeam.length) {
    errorMessage.value = `还有 ${missingTeam.length} 处未填写替补队伍`
    return
  }
  submitting.value = true
  try {
    const payload = {
      batch_no: batchNo.value.trim(),
      提交班组: squad.value.trim(),
      items: selectedIds.value.map((id) => {
        const item = queue.value.find((row) => row.值班日志编号 === id)
        return {
          duty_id: id,
          替补队伍: teams.value[id].trim(),
          替补人员: (persons.value[id] ?? '').trim(),
          // 原样带上核对键，服务端逐项校验塔台、日期、班段。
          塔台编号: item?.塔台编号,
          值班日期: item?.值班日期,
          班次时段: item?.班次时段,
        }
      }),
    }
    const result = await submitBackfillBatch(payload)
    lastBatch.value = result
    if (!result.ok) {
      errorMessage.value = result.message ?? '批量补班提交失败'
      return
    }
    notice.value = result.message ?? ''
    batchNo.value = result.批次号
    if (result.status === '部分办理') {
      notice.value = `批次 ${result.批次号} 部分办理：${result.已办理数} 处已生成凭条，${result.冲突数} 处冲突未生效`
    }
    persistDraft()
    await loadQueueIntoState()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量补班提交失败'
  } finally {
    submitting.value = false
  }
}

function goReceipts() {
  activeBatchNo.value = lastBatch.value?.批次号 ?? ''
  tab.value = 'receipts'
  if (activeBatchNo.value) void openBatch(activeBatchNo.value, 'receipts')
}

async function openBatch(batchNoValue: string, target: 'select' | 'receipts') {
  const number = batchNoValue.trim()
  if (!number) {
    errorMessage.value = '请先填写批次号'
    return
  }
  errorMessage.value = ''
  notice.value = ''
  try {
    const payload = await loadBatch(number)
    if (!payload.ok) {
      errorMessage.value = payload.message ?? `批次 ${number} 不存在`
      return
    }
    openedBatch.value = payload
    activeBatchNo.value = payload.批次号
    if (target === 'select') lastBatch.value = payload
    else tab.value = 'receipts'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '补班批次读取失败'
  }
}

async function signReceipt(receipt: Receipt) {
  errorMessage.value = ''
  notice.value = ''
  const member = (checkInMembers.value[receipt.凭条号] ?? '').trim()
  if (!member) {
    errorMessage.value = `凭条 ${receipt.凭条号} 需要填写签到队员`
    return
  }
  try {
    const result = await checkInReceipt({
      凭条号: receipt.凭条号,
      班号: receipt.班号,
      队员: member,
      替补队伍: receipt.替补队伍,
    })
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    notice.value = result.message
    checkInMembers.value[receipt.凭条号] = ''
    await openBatch(openedBatch.value?.批次号 ?? receipt.批次号, 'receipts')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签到请求失败'
  }
}

async function loadBatches() {
  try {
    const response = await fetch('/api/duty-backfill/batches')
    if (!response.ok) return
    const payload = await response.json()
    batches.value = payload.items ?? []
  } catch {
    batches.value = []
  }
}

onMounted(async () => {
  await Promise.all([refreshAll(), loadBatches()])
  const draft = localStorage.getItem(DRAFT_KEY)
  if (draft && !squad.value) {
    try {
      const parsed = JSON.parse(draft)
      if (parsed.squad) squad.value = parsed.squad
      if (parsed.batchNo) batchNo.value = parsed.batchNo
      if (parsed.defaultTeam) defaultTeam.value = parsed.defaultTeam
    } catch {
      // 草稿损坏时忽略，使用新批次号。
    }
  }
})
</script>
