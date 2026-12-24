// 登录令牌 cookie 存取工具测试（使用最小 document.cookie 桩，不依赖浏览器）。
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  ADMIN_TOKEN_COOKIE_KEY,
  TOKEN_COOKIE_KEY,
  getAdminToken,
  getToken,
  removeAdminToken,
  removeToken,
  setAdminToken,
  setToken
} from '../src/utils/auth.js'

// 在临时 document 桩中执行，结束后恢复原状，避免影响其他用例。
// 桩用 Map 保存各 cookie 的原始写入串，模拟多 cookie 并存与 expires 过期删除。
function withDocumentCookie(fn) {
  const previous = globalThis.document
  const jar = new Map()
  globalThis.document = {
    get cookie() {
      return [...jar.values()].join('; ')
    },
    set cookie(raw) {
      const text = String(raw)
      const name = text.split(';')[0].split('=')[0].trim()
      const expiresMatch = /expires=([^;]+)/i.exec(text)
      if (expiresMatch && new Date(expiresMatch[1]).getTime() <= Date.now()) {
        jar.delete(name)
      } else {
        jar.set(name, text)
      }
    }
  }
  try {
    return fn()
  } finally {
    if (previous === undefined) {
      delete globalThis.document
    } else {
      globalThis.document = previous
    }
  }
}

test('无 cookie 时 getToken 返回空字符串', () => {
  withDocumentCookie(() => {
    assert.equal(TOKEN_COOKIE_KEY, 'sc_token')
    assert.equal(getToken(), '')
  })
})

test('setToken 写入 sc_token，path=/ 且带过期时间', () => {
  withDocumentCookie(() => {
    setToken('header.payload.signature')
    assert.match(globalThis.document.cookie, /^sc_token=header\.payload\.signature; path=\//)
    assert.match(globalThis.document.cookie, /expires=/)
    assert.equal(getToken(), 'header.payload.signature')
  })
})

test('setToken 空值不覆盖已有令牌', () => {
  withDocumentCookie(() => {
    setToken('token-1')
    setToken('')
    setToken(undefined)
    assert.equal(getToken(), 'token-1')
  })
})

test('removeToken 清除令牌后 getToken 返回空字符串', () => {
  withDocumentCookie(() => {
    setToken('token-1')
    removeToken()
    assert.equal(getToken(), '')
    assert.doesNotMatch(globalThis.document.cookie, /^sc_token=token-1/)
  })
})

test('无 cookie 时 getAdminToken 返回空字符串且名称为 sc_admin_token', () => {
  withDocumentCookie(() => {
    assert.equal(ADMIN_TOKEN_COOKIE_KEY, 'sc_admin_token')
    assert.equal(getAdminToken(), '')
  })
})

test('setAdminToken 写入 sc_admin_token，path=/ 且带过期时间，不影响当前令牌', () => {
  withDocumentCookie(() => {
    setToken('current-token')
    setAdminToken('admin-token')
    assert.match(globalThis.document.cookie, /sc_admin_token=admin-token; path=\/; expires=/)
    assert.equal(getAdminToken(), 'admin-token')
    assert.equal(getToken(), 'current-token')
  })
})

test('setAdminToken 空值不覆盖已有管理员令牌', () => {
  withDocumentCookie(() => {
    setAdminToken('admin-token')
    setAdminToken('')
    setAdminToken(undefined)
    assert.equal(getAdminToken(), 'admin-token')
  })
})

test('removeAdminToken 只清除管理员令牌，不影响当前令牌', () => {
  withDocumentCookie(() => {
    setToken('current-token')
    setAdminToken('admin-token')
    removeAdminToken()
    assert.equal(getAdminToken(), '')
    assert.equal(getToken(), 'current-token')
  })
})
