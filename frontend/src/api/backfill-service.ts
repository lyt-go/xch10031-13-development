import { request } from './client'

/** 值守批量补班的接口封装：缺班队列、批次、凭条和签到。 */

export type QueueItem = {
  值班日志编号: number
  塔台编号: string
  值班日期: string
  班次时段: string
  异常情况: string
  status: string
  补班状态: string
  可领取: boolean
  持条班组: string
  凭条号: string
  班号: string
  替补队伍: string
  slot: string
}

export type Receipt = {
  id: number
  凭条号: string
  班号: string
  批次号: string
  提交班组: string
  值班日志编号: number
  塔台编号: string
  值班日期: string
  班次时段: string
  替补队伍: string
  替补人员: string
  status: string
  签到队员: string
  签到时间: string
}

export type BatchItem = {
  值班日志编号: number
  塔台编号: string
  值班日期: string
  班次时段: string
  替补队伍: string
  替补人员: string
  结果: '已办理' | '冲突' | '无效' | '重复'
  说明: string
  凭条号: string
  班号: string
  冲突方: string
  冲突凭条: string
  凭条状态: string
  可领取凭条: boolean
  凭条: Receipt | null
}

export type BatchView = {
  ok: boolean
  批次号: string
  提交班组: string
  提交时间: string
  status: string
  项数: number
  已办理数: number
  冲突数: number
  未办理数: number
  items: BatchItem[]
  receipts: Receipt[]
  replayed?: boolean
  message?: string
}

export type SubmitItem = {
  duty_id: number
  替补队伍: string
  替补人员?: string
  塔台编号?: string
  值班日期?: string
  班次时段?: string
}

async function readJson<T>(response: Response, fallback: string): Promise<T> {
  const payload = await response.json().catch(() => null)
  if (!response.ok || payload === null) throw new Error(fallback)
  return payload as T
}

export async function loadQueue(): Promise<{ items: QueueItem[]; total: number; 可领取数: number }> {
  const response = await request('/api/duty-backfill/queue')
  return await readJson(response, '缺班队列读取失败')
}

export async function submitBackfillBatch(payload: {
  batch_no: string
  提交班组: string
  items: SubmitItem[]
}): Promise<BatchView> {
  const response = await request('/api/duty-backfill/batches', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await readJson(response, '批量补班提交失败')
}

export async function loadBatch(batchNo: string): Promise<BatchView> {
  const response = await request(`/api/duty-backfill/batches/${encodeURIComponent(batchNo)}`)
  return await readJson(response, '补班批次读取失败')
}

export async function listBatchReceipts(batchNo: string): Promise<Receipt[]> {
  const response = await request(`/api/duty-backfill/batches/${encodeURIComponent(batchNo)}`)
  const payload = await readJson<BatchView & { ok: boolean }>(response, '补班凭条读取失败')
  return payload.receipts ?? []
}

export async function checkInReceipt(payload: {
  凭条号: string
  班号: string
  队员: string
  替补队伍?: string
}): Promise<{ ok: boolean; message: string; entry?: Record<string, unknown>; receipt?: Receipt }> {
  const response = await request('/api/duty-backfill/check-in', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await readJson(response, '签到请求失败')
}
