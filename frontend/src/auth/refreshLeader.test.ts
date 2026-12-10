import { describe, expect, it, vi } from 'vitest'
import { createRefreshCoordinator, type ChannelLike } from './refreshLeader'

/** One hub per test: channels in the same hub hear each other, like one browser. */
function makeHub() {
  const channels: FakeChannel[] = []
  class FakeChannel implements ChannelLike {
    onmessage: ((event: { data: unknown }) => void) | null = null
    private open = true
    postMessage(message: unknown) {
      for (const other of channels) {
        if (other === this || !other.open) continue
        // BroadcastChannel delivery is asynchronous; keep that shape here.
        queueMicrotask(() => other.onmessage?.({ data: message }))
      }
    }
    close() {
      this.open = false
    }
  }
  return {
    factory: () => {
      const channel = new FakeChannel()
      channels.push(channel)
      return channel as ChannelLike
    },
    closeAll: () => channels.forEach((channel) => channel.close()),
  }
}

describe('refresh coordination across tabs', () => {
  it('makes one refresh call when two tabs refresh at the same moment', async () => {
    const hub = makeHub()
    const performRefresh = vi.fn(async () => 'token-1')
    const first = createRefreshCoordinator({ performRefresh, channelFactory: hub.factory })
    const second = createRefreshCoordinator({ performRefresh, channelFactory: hub.factory })

    const [a, b] = await Promise.all([first.refresh(), second.refresh()])

    expect(performRefresh).toHaveBeenCalledTimes(1)
    expect(a).toBe('token-1')
    expect(b).toBe('token-1')
    first.close()
    second.close()
  })

  it('lets a tab that joins later borrow the leader result without asking itself', async () => {
    const hub = makeHub()
    const performRefresh = vi.fn(async () => 'token-1')
    const leader = createRefreshCoordinator({ performRefresh, channelFactory: hub.factory })
    await leader.refresh()

    const performSecond = vi.fn(async () => 'token-2')
    const follower = createRefreshCoordinator({
      performRefresh: performSecond,
      channelFactory: hub.factory,
      leaderWaitMs: 200,
      currentToken: () => null,
    })

    // The leader already holds a token this tab does not, so the tab adopts it
    // rather than asking the server to rotate a token a second time.
    await expect(follower.refresh()).resolves.toBe('token-1')
    expect(performSecond).not.toHaveBeenCalled()
    leader.close()
    follower.close()
  })

  it('takes over when the leader tab closes mid-refresh', async () => {
    const hub = makeHub()
    const leaderRefresh = vi.fn(async () => 'leader-token')
    const leader = createRefreshCoordinator({ performRefresh: leaderRefresh, channelFactory: hub.factory })
    await leader.refresh()

    const followerRefresh = vi.fn(async () => 'follower-token')
    const follower = createRefreshCoordinator({
      performRefresh: followerRefresh,
      channelFactory: hub.factory,
      leaderWaitMs: 5000,
    })
    // A follower knows it is not the leader once it has heard a leader speak.
    const pending = follower.refresh()
    leader.close()

    await expect(pending).resolves.toBe('follower-token')
    expect(followerRefresh).toHaveBeenCalledTimes(1)
    follower.close()
  })

  it('passes a failed refresh to the other tabs instead of hanging', async () => {
    const hub = makeHub()
    const performRefresh = vi.fn(async () => null)
    const first = createRefreshCoordinator({ performRefresh, channelFactory: hub.factory })
    const second = createRefreshCoordinator({ performRefresh, channelFactory: hub.factory })

    const [a, b] = await Promise.all([first.refresh(), second.refresh()])

    expect(a).toBeNull()
    expect(b).toBeNull()
    expect(performRefresh).toHaveBeenCalledTimes(1)
    first.close()
    second.close()
  })
})
