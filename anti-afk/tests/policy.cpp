#include "policy.hpp"
#include <cassert>
#include <limits>
#include <random>
#include <cstdio>

int main() {
    using namespace afk;
    static_assert(quietMs == 60000 && periodMs == 180000);
    Schedule clock;
    clock.activity(7);
    assert(clock.remaining(7) == 60000 && clock.remaining(60006) == 1 && clock.remaining(60007) == 0);
    clock.sent(60007);
    for (int64_t now = 61000; now < 239000; now += 9000) {
        clock.focus(now);
        assert(clock.remaining(now) == 240007 - now);
    }
    clock.focus(240000);
    assert(clock.remaining(240000) == 500);
    clock = {};
    clock.sent(60007);
    clock.activity(80000);
    assert(clock.remaining(80000) == 160007);
    clock.activity(240006);
    assert(clock.remaining(240007) == 59999);
    assert(clock.remaining(900000) == 0);
    clock.sent(900000);
    assert(clock.remaining(900001) == 179999);
    // Model a full day with 500 ms polling, no indefinite burst or drift.
    clock = {};
    clock.activity(0);
    int sent = 0;
    for (int64_t now = 0; now < 86400000; now += 500) {
        if (!clock.remaining(now)) {
            assert(now == 60000 + sent * 180000);
            clock.sent(now);
            ++sent;
        }
    }
    assert(sent == 480);
    // A day of focus changes, held controls, delayed callbacks and failed
    // deliveries. A focus-only visit must not restart the one-minute timer.
    clock = {};
    clock.activity(0);
    int successes = 0, drops = 0;
    int64_t previous = 0;
    for (int64_t now = 0; now < 86400000; now += 500) {
        if (now % 9500 == 0)
            clock.focus(now);
        if (now % 7800000 < 20000)
            clock.activity(now);
        if (now % 3600000 < 12000 || clock.remaining(now))
            continue;
        if (successes % 7 == 0 && clock.failures < 3) {
            clock.interrupted(now);
            ++drops;
            continue;
        }
        assert((!previous || now - previous >= periodMs) && now - previous < 300000);
        clock.sent(now);
        ++successes;
        previous = now;
    }
    assert(successes > 450 && drops > 190);
    printf("PASS 24h changing focus and missed ticks: %d completed, %d retries\n", successes, drops);
    // Busy seat intervals delay only the current attempt. A mouse button
    // held by another application every 30 s must never starve Sober.
    clock = {};
    clock.activity(0);
    sent = 0;
    for (int64_t now = 0; now < 1800000; now += 500) {
        if (now % 30000 == 0)
            continue;
        if (!clock.remaining(now)) {
            assert(now == 60500 + sent * periodMs);
            clock.sent(now);
            ++sent;
        }
    }
    assert(sent == 10);
    // Interrupted requests back off without consuming a three-minute slot.
    clock = {};
    int64_t t = 5000;
    for (int delay : {2000, 4000, 8000, 16000, 30000, 30000, 30000}) {
        clock.interrupted(t);
        assert(clock.remaining(t) == delay && clock.remaining(t + delay - 1) == 1);
        t += delay;
        assert(!clock.remaining(t));
    }
    clock.sent(t);
    assert(clock.remaining(t) == periodMs && clock.failures == 0);
    t += periodMs;
    clock.interrupted(t);
    assert(clock.remaining(t) == retryMs);
    clock.activity(t + 100);
    assert(clock.remaining(t + 100) == quietMs);
    puts("PASS unrelated holds, retry backoff, recovery and local input priority");
    assert(!makePath(16, 15, 5, 5));
    assert(!makePath(15, 16, 5, 5));
    assert(!makePath(512, 512, 512, 1));
    assert(!makePath(512, 512, -1, 0));
    assert(!makePath(512, 512, 1, 512));
    assert(!makePath(512, 512, 1, -1));
    assert(!makePath(512, 512, 511.99999, 2));
    assert(!makePath(std::numeric_limits<double>::infinity(), 99, 1, 1));
    assert(!makePath(16, 16, std::numeric_limits<double>::quiet_NaN(), 1));
    assert(makePath(2560, 1331, 1280, 665.5)->out == 1276 * 256);
    assert(makePath(125, 1323, 62.5, 661.5)->x == 16000);
    std::mt19937 gen(37);
    for (int i = 0; i < 200000; ++i) {
        const int w = 16 + gen() % 16384, h = 16 + gen() % 16384;
        const int x = gen() % (w * 256), y = gen() % (h * 256);
        auto p = makePath(w, h, x / 256., y / 256.);
        assert(p && p->x == x && p->y == y);
        assert(std::abs(p->out - p->x) == 1024 && p->out >= 0 && p->out < w * 256);
    }
    puts("PASS 24h cadence, activity deferral, overdue tick, 200000 exact returns, invalid geometry");
}
