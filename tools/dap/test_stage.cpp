// Host checks for the screen-relative stage, the stillness recenter, the stall
// watchdog, and the memoryless 60 ms predictor.
#include "DapPrediction.h"
#include "DapStage.h"

#include <Eigen/Geometry>

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <string>

namespace {

int failures = 0;

void expect(bool ok, const std::string& name) {
    if (ok) return;
    std::cerr << "FAIL " << name << "\n";
    ++failures;
}

void expectNear(float value, float target, float tol, const std::string& name) {
    if (std::abs(value - target) <= tol) return;
    std::cerr << "FAIL " << name << " value=" << value << " target=" << target << "\n";
    ++failures;
}

android::dap::Quat yaw(float degrees) {
    return android::dap::Quat::yaw(degrees * android::dap::kPi / 180.f);
}

float signedYawDegrees(android::dap::Quat q) {
    q = q.normalized();
    // Pure yaw about Z: angle = 2 * atan2(z, w), after the w>=0 canonicalization
    // is undone by the sign of z.
    return std::atan2(q.z, q.w) * 2.f * 180.f / android::dap::kPi;
}

void checkQuaternionMatchesEigen() {
    const auto e = Eigen::Quaternionf(Eigen::AngleAxisf(0.7f, Eigen::Vector3f(0.2f, 0.5f, 0.8f).normalized()));
    const auto f = Eigen::Quaternionf(Eigen::AngleAxisf(-0.4f, Eigen::Vector3f::UnitY()));
    const auto p = e * f;
    android::dap::Quat a{e.w(), e.x(), e.y(), e.z()};
    android::dap::Quat b{f.w(), f.x(), f.y(), f.z()};
    const android::dap::Quat c = (a * b).normalized();
    const Eigen::Quaternionf got(c.w, c.x, c.y, c.z);
    expect(got.angularDistance(p.normalized()) < 1e-4f, "quaternion product matches Eigen");
    expectNear(a.angularDistance(b), e.angularDistance(f), 1e-4f, "angular distance matches Eigen");
}

void checkPhoneAnchor() {
    using android::dap::HeadStage;
    HeadStage stage;
    stage.noteScreen(0, yaw(0.f), false, 0);
    auto start = stage.onHead(0, yaw(0.f), false);
    expect(start.referenceReset, "startup reference reset");
    expect(start.anchored, "startup anchored");
    expectNear(signedYawDegrees(start.stageToHead), 0.f, 0.2f, "startup center");

    auto turned = stage.onHead(20'000'000, yaw(30.f), false);
    expect(turned.anchored, "head turn stays anchored");
    expect(!turned.slewing, "head turn is not a recenter");
    expectNear(signedYawDegrees(turned.stageToHead), 30.f, 0.5f, "head yaw passes through");
    expect(std::abs(signedYawDegrees(turned.stageToHead) - 0.f) > 20.f,
           "phone-fixed head turn is not dropped");

    // Body and phone rotate together. The raw buds yaw is 30 degrees and must
    // not be what Dolby receives.
    stage.noteScreen(40'000'000, yaw(30.f), false, 40'000'000);
    auto together = stage.onHead(40'000'000, yaw(30.f), false);
    expectNear(signedYawDegrees(together.stageToHead), 0.f, 0.5f, "shared yaw cancels");
    expect(std::abs(signedYawDegrees(together.stageToHead) - 30.f) > 20.f,
           "shared yaw is not the raw buds pose");

    // Phone turns further, head stays. Center follows the phone.
    stage.noteScreen(60'000'000, yaw(50.f), false, 60'000'000);
    auto phone = stage.onHead(60'000'000, yaw(30.f), false);
    expectNear(signedYawDegrees(phone.stageToHead), -20.f, 0.5f, "phone yaw moves the stage");
    expect(std::abs(signedYawDegrees(phone.stageToHead)) > 10.f, "phone motion is audible");
}

void checkDriftClearsOnStillness() {
    using android::dap::HeadStage;
    HeadStage stage;
    stage.noteScreen(0, yaw(0.f), false, 0);
    stage.onHead(0, yaw(0.f), false);
    bool recentered = false;
    float raw = 0.f;
    float staged = 0.f;
    // 4 deg/s walk, sampled at 10 Hz. The phone stays put, as in the report.
    for (int64_t t = 100'000'000; t <= 7'000'000'000; t += 100'000'000) {
        raw = 4.f * static_cast<float>(t) / 1e9f;
        stage.noteScreen(t, yaw(0.f), false, t);
        auto sample = stage.onHead(t, yaw(raw), false);
        staged = signedYawDegrees(sample.stageToHead);
        if (sample.event != nullptr && std::string(sample.event) == "recenter still") recentered = true;
        if (t == 5'000'000'000) {
            expectNear(staged, raw, 2.f, "walk is still present before the head rests");
            expect(!recentered, "no recenter while yaw is walking");
        }
    }
    expect(!recentered, "six seconds of walking does not fill a still window");
    for (int64_t t = 7'100'000'000; t <= 16'000'000'000; t += 100'000'000) {
        stage.noteScreen(t, yaw(0.f), false, t);
        auto sample = stage.onHead(t, yaw(raw), false);
        staged = signedYawDegrees(sample.stageToHead);
        if (sample.event != nullptr && std::string(sample.event) == "recenter still") recentered = true;
    }
    expect(recentered, "holding still recenters the walked yaw");
    expectNear(staged, 0.f, 1.5f, "center returns after the slew");
    expect(std::abs(raw) > 20.f, "raw buds yaw remains walked off");
}

void checkOscillationDoesNotRecenter() {
    using android::dap::HeadStage;
    HeadStage stage;
    stage.noteScreen(0, yaw(0.f), false, 0);
    stage.onHead(0, yaw(0.f), false);
    bool recentered = false;
    float peak = 0.f;
    for (int i = 1; i <= 200; ++i) {
        const int64_t t = i * 100'000'000LL;
        const float y = 40.f * std::sin(2.f * android::dap::kPi * static_cast<float>(t) / 2e9f);
        stage.noteScreen(t, yaw(0.f), false, t);
        auto sample = stage.onHead(t, yaw(y), false);
        if (sample.event != nullptr && std::string(sample.event) == "recenter still") recentered = true;
        peak = std::max(peak, std::abs(signedYawDegrees(sample.stageToHead)));
    }
    expect(!recentered, "a 40 degree oscillation is not a still head");
    expect(peak > 30.f, "oscillation is forwarded");
}

void checkStillnessWithJitter() {
    using android::dap::HeadStage;
    for (int64_t period : {20'000'001LL, 20'100'000LL, 0LL}) {
        HeadStage stage;
        stage.onHead(0, yaw(0.f), false);
        int64_t now = 0;
        int64_t first = 0;
        int count = 0;
        float last = 0.f;
        for (int i = 1; i <= 500; ++i) {
            now += period ? period : 20'000'000 + (i * 123457LL) % 300001 - 150000;
            auto sample = stage.onHead(now, yaw(28.f), false);
            if (sample.event && std::string(sample.event) == "recenter still") {
                if (++count == 1) first = now;
            }
            last = signedYawDegrees(sample.stageToHead);
        }
        expect(count == 1, "one recenter under imperfect sampling");
        expect(first >= HeadStage::kDefaultStillNs && first < HeadStage::kDefaultStillNs + 100'000'000,
               "recenter after the whole window without an exact timestamp");
        expectNear(last, 0.f, 0.1f, "jittered hold reaches center");
    }

    HeadStage interrupted;
    interrupted.onHead(0, {}, false);
    for (int i = 1; i <= 295; ++i) {
        interrupted.onHead(i * 20'000'000LL, yaw(28.f), false);
    }
    const auto resumed = interrupted.onHead(7'000'000'000, yaw(28.f), false);
    expect(!resumed.event && !resumed.slewing, "a stall cannot complete a stillness window");
}

void checkRelativePrediction() {
    using android::dap::HeadStage;
    using android::dap::Quat;
    const Eigen::Vector3f rate(0.f, 0.f, 1.f);
    HeadStage stage;
    stage.noteScreen(0, {}, false, 0);
    stage.onHead(0, {}, true);
    // The sensor reports 20 ms of rotation. Callback delivery is 3 ms late.
    stage.noteScreen(23'000'000, Quat::yaw(0.02f), false, 20'000'000);
    const auto shared = stage.onHead(23'000'000, Quat::yaw(0.02f), false);
    expect(shared.command(rate, 60).angularDistance(Eigen::Quaternionf::Identity()) < 1e-4f,
           "a shared turn cancels even after prediction");

    // A fixed offset tilts the head's local velocity axis relative to the phone.
    const auto tilt = Quat::rotateY(0.6f);
    stage.noteScreen(43'000'000, Quat::yaw(0.04f), false, 40'000'000);
    const auto offset = stage.onHead(43'000'000, Quat::yaw(0.04f) * tilt, false);
    const Eigen::Vector3f local = tilt.eigen().conjugate() * rate;
    expect(offset.command(local, 60).angularDistance(tilt.eigen()) < 1e-4f,
           "shared motion cancels in the local head frame");

    stage.noteScreen(63'000'000, Quat::yaw(0.04f), false, 60'000'000);
    const auto moving = stage.onHead(63'000'000, Quat::yaw(0.06f), false);
    expect(moving.command(rate, 60).angularDistance(Quat::yaw(0.08f).eigen()) < 1e-4f,
           "head-only motion against a fixed screen keeps the 60 ms lead");
    int64_t t = 600'000'000;
    for (float sign : {-1.f, 1.f}) {
        const auto held = stage.onHead(t, yaw(75.f), false);
        expect(held.command(sign * rate, 60).angularDistance(moving.stageToHead.eigen()) < 1e-4f,
               "a stale screen holds the fused pose for both head velocity signs");
        t += 20'000'000;
    }
    HeadStage headOnly;
    headOnly.onHead(0, {}, true);
    const auto raw = headOnly.onHead(20'000'000, Quat::yaw(0.02f), false);
    expect(raw.command(rate, 60).angularDistance(Quat::yaw(0.08f).eigen()) < 1e-4f,
           "head-only fallback still predicts");
}

void checkHeadMailbox() {
    using namespace android::dap;
    HeadMailbox heads;
    HeadStage stage;
    const auto zero = Eigen::Vector3f::Zero().eval();
    heads.put(1, {}, zero, false);
    auto start = heads.take(1);
    expect(start && start->recenter, "first head sample starts the reference");
    if (!start) return;
    stage.noteScreen(1, {}, false, 1);
    stage.onHead(start->receivedNs, start->rotation, start->recenter);
    for (int i = 1; i <= 50; ++i) {
        const int64_t t = 1 + i * 20'000'000LL;
        stage.noteScreen(t, yaw(35.f), false, t);
        expect(!heads.pending() && !heads.take(t), "screen events cannot replay the previous head");
    }
    expect(considerStall(1'000'000'001, 1, heads.lastReceivedNs(), 0).restart,
           "screen traffic cannot delay the head watchdog");
    heads.put(1'010'000'000, yaw(60.f), zero, true);
    expect(!heads.take(1'010'000'000 + kPoseStaleNs), "discard a stalled mailbox sample");
    heads.put(1'530'000'000, yaw(10.f), zero, false);
    heads.put(1'550'000'000, yaw(15.f), zero, false);
    auto resumed = heads.take(1'550'000'000);
    expect(resumed && resumed->recenter, "reference reset survives stale and overwritten reports");
    if (resumed) expectNear(signedYawDegrees(resumed->rotation), 15.f, 0.1f, "newest head resumes");
    expect(!heads.take(1'560'000'000), "resumed sample is forwarded once");
}

void checkScreenHoldAndDisplay() {
    using android::dap::HeadStage;
    HeadStage stage;
    stage.noteScreen(0, yaw(0.f), false, 0);
    stage.onHead(0, yaw(0.f), false);
    stage.noteScreen(20'000'000, yaw(0.f), false, 20'000'000);
    auto live = stage.onHead(20'000'000, yaw(25.f), false);
    expectNear(signedYawDegrees(live.stageToHead), 25.f, 0.5f, "pre-stall yaw");

    // One jump past the 500 ms freshness window. Intermediate samples would
    // still be fresh and would correctly follow the head.
    auto held = stage.onHead(20'000'000 + android::dap::HeadStage::kScreenFreshNs + 50'000'000,
                             yaw(80.f), false);
    expect(!held.anchored, "stale screen is not anchored");
    expect(held.event != nullptr && std::string(held.event) == "screen anchor lost",
           "screen loss is logged");
    expectNear(signedYawDegrees(held.stageToHead), 25.f, 1.f, "hold last fused pose");
    auto stillHeld = stage.onHead(20'000'000 + android::dap::HeadStage::kScreenFreshNs + 250'000'000,
                                  yaw(80.f), false);
    expectNear(signedYawDegrees(stillHeld.stageToHead), 25.f, 1.f, "hold persists");
    expect(stillHeld.event == nullptr, "screen loss is not logged again");

    HeadStage displayed;
    displayed.noteScreen(0, yaw(0.f), false, 0);
    displayed.onHead(0, yaw(0.f), false);
    displayed.setDisplayDegrees(90);
    displayed.noteScreen(20'000'000, yaw(0.f), false, 20'000'000);
    auto mid = displayed.onHead(20'000'000, yaw(0.f), false);
    expect(mid.slewing || mid.event != nullptr, "display rotation starts a slew");
    // 90 degrees at 0.8 rad/s takes about two seconds. Step across it.
    android::dap::StageUpdate done = mid;
    for (int i = 2; i <= 40; ++i) {
        const int64_t t = i * 100'000'000LL;
        displayed.noteScreen(t, yaw(0.f), false, t);
        done = displayed.onHead(t, yaw(0.f), false);
    }
    const android::dap::Quat expected = android::dap::Quat::rotateY(android::dap::kPi / 2.f);
    expect(done.stageToHead.angularDistance(expected) < 0.08f, "logical display yaw is applied");
}

void checkPredictionDoesNotAccumulate() {
    using android::dap::predict;
    const Eigen::Quaternionf identity = Eigen::Quaternionf::Identity();
    const Eigen::Vector3f slow(0.f, 0.f, 0.1f);
    const Eigen::Vector3f fast(0.f, 0.f, 1.f);
    expect(predict(identity, slow, 60).isApprox(identity), "slow drift is not amplified");
    const auto once = predict(identity, fast, 60);
    expect(once.angularDistance(identity) > 0.05f && once.angularDistance(identity) < 0.07f,
           "60 ms at 1 rad/s leads by about 0.06 rad");
    // Memoryless: repeating the same absolute sample never walks the pose.
    auto again = once;
    for (int i = 0; i < 1000; ++i) again = predict(identity, fast, 60);
    expect(again.angularDistance(once) < 1e-4f, "prediction is memoryless");

    // Where the head is actually moving, the 60 ms lead matches the later
    // sample. Near a reversal the predictor refuses a tiny rate, so those
    // points are skipped. The signed error has to average out.
    double signedError = 0;
    int n = 0;
    const float amplitude = 0.7f;
    const float omega = 2.f * android::dap::kPi * 0.5f;
    for (int i = 0; i < 400; ++i) {
        const float t = i * 0.02f;
        const float angle = amplitude * std::sin(omega * t);
        const float rate = amplitude * omega * std::cos(omega * t);
        if (std::abs(rate) < 0.5f) continue;
        const Eigen::Quaternionf pose(Eigen::AngleAxisf(angle, Eigen::Vector3f::UnitZ()));
        const auto predicted = predict(pose, Eigen::Vector3f(0.f, 0.f, rate), 60);
        const float future = amplitude * std::sin(omega * (t + 0.06f));
        const Eigen::Quaternionf truth(Eigen::AngleAxisf(future, Eigen::Vector3f::UnitZ()));
        expect(predicted.angularDistance(truth) < 0.03f, "60 ms lead tracks the oscillation");
        signedError += 2.f * std::atan2(predicted.z(), predicted.w()) - future;
        ++n;
        if (failures > 8) return;
    }
    expect(n > 100, "oscillation covered the fast part of the swing");
    if (n > 0) {
        expect(std::abs(signedError / n) < 0.01, "prediction adds no rightward bias");
    }
}

void checkStallWatchdog() {
    using android::dap::considerStall;
    using android::dap::kPoseRestartCooldownNs;
    using android::dap::kPoseStaleNs;
    // Final sensorservice snapshot: moto buds+ last event 18:12:43.832 while the
    // client was still enabled (disconnected only at 18:13:03). Drop noted at
    // 18:12:43. Use that gap, not the absolute wall clock.
    const int64_t active = 1'000'000'000;
    const int64_t last = active + 20'000'000'000;
    expect(!considerStall(last + kPoseStaleNs - 1, active, last, 0).stale, "499 ms is alive");
    auto due = considerStall(last + kPoseStaleNs, active, last, 0);
    expect(due.stale && due.restart, "500 ms gap restarts the head sensor");
    auto cooling = considerStall(last + kPoseStaleNs + 100'000'000, active, last,
                                 last + kPoseStaleNs);
    expect(cooling.stale && !cooling.restart, "cooldown suppresses a second restart");
    auto again = considerStall(last + kPoseStaleNs + kPoseRestartCooldownNs, active, last,
                               last + kPoseStaleNs);
    expect(again.restart, "restart is allowed after the cooldown");
    expect(!considerStall(active + 100'000'000, active, 0, 0).stale, "grace before the first sample");
    expect(!considerStall(active + 5'000'000'000, 0, last, 0).stale, "inactive session is left alone");
}

}  // namespace

int main() {
    checkQuaternionMatchesEigen();
    checkPhoneAnchor();
    checkDriftClearsOnStillness();
    checkStillnessWithJitter();
    checkRelativePrediction();
    checkHeadMailbox();
    checkOscillationDoesNotRecenter();
    checkScreenHoldAndDisplay();
    checkPredictionDoesNotAccumulate();
    checkStallWatchdog();
    if (failures) {
        std::cerr << failures << " failure(s)\n";
        return 1;
    }
    std::cout << "dap stage tests passed\n";
    return 0;
}
