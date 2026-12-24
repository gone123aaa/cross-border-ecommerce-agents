// 统一响应外壳拆包、401/403 判定与错误消息纯函数测试。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  FORBIDDEN_CODE,
  SUCCESS_CODE,
  UNAUTHORIZED_CODE,
  hasAuthorizationHeader,
  isForbiddenStatus,
  isSuccessBody,
  isUnauthorizedStatus,
  resolveErrorMessage,
  unwrapResponse
} from '../src/utils/http.js'

test('成功响应外壳拆包返回 data', () => {
  const body = { code: 0, message: 'success', data: { token: 't', user: { username: 'planner' } }, traceId: 'tr-1' }
  assert.equal(SUCCESS_CODE, 0)
  assert.equal(isSuccessBody(body), true)
  assert.deepEqual(unwrapResponse(body), {
    ok: true,
    data: { token: 't', user: { username: 'planner' } },
    message: 'success',
    traceId: 'tr-1'
  })
})

test('成功但 data 为 null（如登出）也能正确拆包', () => {
  const body = { code: 0, message: 'success', data: null, traceId: 'tr-2' }
  const result = unwrapResponse(body)
  assert.equal(result.ok, true)
  assert.equal(result.data, null)
})

test('失败外壳保留业务码、消息与 traceId', () => {
  const result = unwrapResponse({ code: 40100, message: '用户名或密码错误', data: null, traceId: 'tr-3' })
  assert.deepEqual(result, {
    ok: false,
    code: 40100,
    message: '用户名或密码错误',
    traceId: 'tr-3'
  })
})

test('非统一外壳（空体、HTML、字符串）判为失败并给默认消息', () => {
  for (const body of [null, undefined, '', '<html>bad gateway</html>', { message: '缺 code' }]) {
    assert.equal(isSuccessBody(body), false)
    const result = unwrapResponse(body)
    assert.equal(result.ok, false)
    assert.equal(result.code, null)
    assert.equal(result.message, '请求失败')
  }
})

test('401 未登录判定：HTTP 401 或业务码 40100', () => {
  assert.equal(UNAUTHORIZED_CODE, 40100)
  assert.equal(isUnauthorizedStatus(401, undefined), true)
  assert.equal(isUnauthorizedStatus(401, 40100), true)
  assert.equal(isUnauthorizedStatus(200, 40100), true)
  assert.equal(isUnauthorizedStatus(403, 40300), false)
  assert.equal(isUnauthorizedStatus(400, 40000), false)
  assert.equal(isUnauthorizedStatus(undefined, undefined), false)
})

test('403 越权判定：HTTP 403 或业务码 40300', () => {
  assert.equal(FORBIDDEN_CODE, 40300)
  assert.equal(isForbiddenStatus(403, undefined), true)
  assert.equal(isForbiddenStatus(403, 40300), true)
  assert.equal(isForbiddenStatus(200, 40300), true)
  assert.equal(isForbiddenStatus(401, 40100), false)
  assert.equal(isForbiddenStatus(500, 50000), false)
  assert.equal(isForbiddenStatus(undefined, undefined), false)
})

test('错误消息优先使用后端消息', () => {
  assert.equal(
    resolveErrorMessage({ status: 400, code: 40000, message: '请求参数校验失败' }),
    '请求参数校验失败'
  )
  assert.equal(
    resolveErrorMessage({ status: 401, code: 40100, message: '用户名或密码错误' }),
    '用户名或密码错误'
  )
  assert.equal(
    resolveErrorMessage({ status: 409, code: 40900, message: '  审批单状态不允许该操作  ' }),
    '审批单状态不允许该操作'
  )
})

test('后端消息缺失时按状态/业务码回退中文提示', () => {
  assert.equal(resolveErrorMessage({ status: 401 }), '登录已过期，请重新登录')
  assert.equal(resolveErrorMessage({ code: 40100 }), '登录已过期，请重新登录')
  assert.equal(resolveErrorMessage({ status: 403 }), '当前角色无权执行该操作')
  assert.equal(resolveErrorMessage({ code: 40300 }), '当前角色无权执行该操作')
  assert.equal(resolveErrorMessage({ status: 500, message: '   ' }), '服务暂时不可用，请稍后重试')
  assert.equal(resolveErrorMessage({}), '服务暂时不可用，请稍后重试')
  assert.equal(resolveErrorMessage(), '服务暂时不可用，请稍后重试')
  assert.equal(resolveErrorMessage({}, '自定义兜底'), '自定义兜底')
})

test('hasAuthorizationHeader 识别显式指定的 Authorization（大小写不敏感）', () => {
  assert.equal(hasAuthorizationHeader({ Authorization: 'Bearer admin-token' }), true)
  assert.equal(hasAuthorizationHeader({ authorization: 'Bearer admin-token' }), true)
  assert.equal(hasAuthorizationHeader({ Authorization: '' }), false)
  assert.equal(hasAuthorizationHeader({}), false)
  assert.equal(hasAuthorizationHeader(null), false)
  assert.equal(hasAuthorizationHeader(undefined), false)
})
