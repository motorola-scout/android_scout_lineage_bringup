// SPDX-License-Identifier: Apache-2.0
// Screen-relative pose for the stereo Dolby path.
//
// SensorPoseProvider already delivers both poses in the libheadtracking frame
// (the screen sample includes that provider's rotateX(-pi/2) adaptation).
// Dolby parameter 0x203 consumes the same absolute rotation vector as the
// head-tracker sample. HeadTrackingProcessor::getHeadToStagePose() is the
// inverse of that convention (headToStage = screenToHead.inverse() when the
// stage sits on the screen), so the value forwarded to Dolby is screenToHead:
// inverse(biased screen) * biased head.
//
// The product and the bias recenter are the ones in ScreenHeadFusion and
// PoseBias. Two differences are required on this route. SpatializerPoseController
// is not running while Dolby owns tracking, and HeadTrackingProcessor recenters
// the head whenever the screen is moving, which locks the stage to the world.
// Both biases recenter together only after the relative pose has been still, so
// a phone turn moves the stage on the next sample and a buds-only yaw walk is
// removed once the head rests.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <deque>

namespace android::dap {

inline constexpr float kPi = 3.14159265358979323846f;

struct Quat {
    float w = 1.f;
    float x = 0.f;
    float y = 0.f;
    float z = 0.f;

    static Quat axisAngle(float ax, float ay, float az, float radians) {
        const float half = 0.5f * radians;
        const float s = std::sin(half);
        return Quat{std::cos(half), ax * s, ay * s, az * s}.normalized();
    }

    static Quat yaw(float radians) { return axisAngle(0.f, 0.f, 1.f, radians); }

    static Quat rotateY(float radians) { return axisAngle(0.f, 1.f, 0.f, radians); }

    Quat operator*(Quat o) const {
        return {w * o.w - x * o.x - y * o.y - z * o.z, w * o.x + x * o.w + y * o.z - z * o.y,
                w * o.y - x * o.z + y * o.w + z * o.x, w * o.z + x * o.y - y * o.x + z * o.w};
    }

    Quat conjugate() const { return {w, -x, -y, -z}; }

    Quat normalized() const {
        const float n = std::sqrt(w * w + x * x + y * y + z * z);
        if (n < 1e-8f) return {};
        Quat q{w / n, x / n, y / n, z / n};
        if (q.w < 0.f) {
            q.w = -q.w;
            q.x = -q.x;
            q.y = -q.y;
            q.z = -q.z;
        }
        return q;
    }

    float angularDistance(Quat o) const {
        const Quat a = normalized();
        const Quat b = o.normalized();
        float d = std::abs(a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z);
        d = std::min(1.f, d);
        return 2.f * std::acos(d);
    }

    float degreesFromIdentity() const { return angularDistance(Quat{}) * (180.f / kPi); }
};

struct StageUpdate {
    Quat stageToHead;
    // Sensor reference changed. The caller sends 0x204. Stillness correction
    // does not: it slews the absolute pose Dolby already treats as orientation.
    bool referenceReset = false;
    bool anchored = false;
    bool slewing = false;
    // Null unless this sample should be logged.
    const char* event = nullptr;
    float eventDegrees = 0.f;
};

struct StallDecision {
    bool stale = false;
    bool restart = false;
};

inline constexpr int64_t kPoseStaleNs = 500'000'000;
inline constexpr int64_t kPoseRestartCooldownNs = 2'000'000'000;

// Quiet pose stream while the session is still active. lastSampleNs == 0 keeps
// a grace period from activeSinceNs. Restarts are at most one every two seconds.
inline StallDecision considerStall(int64_t nowNs, int64_t activeSinceNs, int64_t lastSampleNs,
                                   int64_t lastRestartNs) {
    if (activeSinceNs <= 0 || nowNs < activeSinceNs) return {};
    const int64_t reference = lastSampleNs > 0 ? lastSampleNs : activeSinceNs;
    if (nowNs - reference < kPoseStaleNs) return {};
    const bool cooled = lastRestartNs <= 0 || nowNs - lastRestartNs >= kPoseRestartCooldownNs;
    return {true, cooled};
}

class HeadStage {
public:
    static constexpr int64_t kDefaultStillNs = 6'000'000'000;
    static constexpr float kStillRadians = 10.5f * kPi / 180.f;
    static constexpr float kSlewRadPerSec = 0.8f;
    static constexpr int64_t kScreenFreshNs = 500'000'000;
    static constexpr int64_t kMaxSlewStepNs = 100'000'000;
    static constexpr int64_t kMinStillNs = 1'500'000'000;
    static constexpr int64_t kMaxStillNs = 15'000'000'000;

    void reset() { *this = HeadStage{}; }

    void setDisplayDegrees(int degrees) {
        if (degrees != 0 && degrees != 90 && degrees != 180 && degrees != 270) return;
        const float radians = degrees * kPi / 180.f;
        if (std::abs(radians - mDisplay) < 1e-4f) return;
        mDisplay = radians;
        mDisplayChanged = true;
    }

    void setStillWindowNs(int64_t windowNs) {
        mStillNs = std::clamp(windowNs, kMinStillNs, kMaxStillNs);
    }

    void noteScreen(int64_t timestampNs, Quat worldToScreen, bool discontinuity) {
        mScreen = worldToScreen.normalized();
        mScreenTimeNs = timestampNs;
        mHaveScreen = true;
        if (discontinuity) mScreenBiasValid = false;
    }

    void forgetScreen() {
        mHaveScreen = false;
        mScreenBiasValid = false;
    }

    StageUpdate onHead(int64_t timestampNs, Quat worldToHead, bool discontinuity) {
        mHead = worldToHead.normalized();
        StageUpdate update;

        if (!mHeadBiasValid || discontinuity) {
            const float error = mHaveOutput ? mOutput.degreesFromIdentity() : 0.f;
            recenterHead();
            // The buds' world frame just changed. The phone bias was estimated
            // in the old frame and is relatched from the next screen sample.
            if (discontinuity) mScreenBiasValid = false;
            mArmed = false;
            mWindow.clear();
            if (discontinuity && mHaveOutput) {
                update.referenceReset = true;
                update.event = "recenter discontinuity";
                update.eventDegrees = error;
                mSlewing = true;
            }
        }

        if (screenFresh(timestampNs) && !mScreenBiasValid) recenterScreen();

        const bool fresh = screenFresh(timestampNs);
        const bool anchored = fresh && mScreenBiasValid;
        // A dead phone sensor must not swing the stage onto the buds' absolute
        // yaw. Hold the last fused pose until the screen stream returns.
        const bool hold = mHaveScreen && !anchored && mHaveOutput;
        if (update.event == nullptr && mHaveOutput && anchored != mWasAnchored) {
            update.event = anchored ? "screen anchor acquired" : "screen anchor lost";
            update.eventDegrees = mOutput.degreesFromIdentity();
            if (anchored) mSlewing = true;
        }
        mWasAnchored = anchored;

        if (mDisplayChanged && mHaveOutput && anchored) {
            if (update.event == nullptr) update.event = "display rotation";
            mSlewing = true;
        }
        mDisplayChanged = false;

        Quat target = hold ? mOutput : compose(anchored);
        if (hold) mSlewing = false;
        if (!hold && mHeadBiasValid && update.event == nullptr &&
            considerStill(timestampNs, target)) {
            update.event = "recenter still";
            update.eventDegrees = target.degreesFromIdentity();
            recenterHead();
            if (anchored) recenterScreen();
            mArmed = false;
            mWindow.clear();
            mSlewing = mHaveOutput;
            target = compose(anchored);
        }

        const int64_t dt = mHaveOutput ? std::clamp(timestampNs - mLastHeadNs, int64_t{0},
                                                    kMaxSlewStepNs)
                                       : 0;
        if (!mHaveOutput) {
            mOutput = target;
            update.event = "recenter start";
            update.eventDegrees = 0.f;
            update.referenceReset = true;
        } else if (mSlewing) {
            const float maxStep = kSlewRadPerSec * static_cast<float>(dt) * 1e-9f;
            mOutput = stepToward(mOutput, target, maxStep);
            if (mOutput.angularDistance(target) < 0.01f) {
                mOutput = target;
                mSlewing = false;
            }
        } else {
            mOutput = target;
        }

        mHaveOutput = true;
        mLastHeadNs = timestampNs;
        update.stageToHead = mOutput;
        update.anchored = anchored;
        update.slewing = mSlewing;
        return update;
    }

private:
    struct Stamp {
        int64_t t;
        Quat q;
    };

    Quat logicalScreen() const { return (mScreen * Quat::rotateY(-mDisplay)).normalized(); }

    Quat compose(bool anchored) const {
        const Quat head = (mHeadBias * mHead).normalized();
        if (!anchored) return head;
        const Quat screen = (mScreenBias * logicalScreen()).normalized();
        return (screen.conjugate() * head).normalized();
    }

    bool screenFresh(int64_t nowNs) const {
        if (!mHaveScreen) return false;
        if (mScreenTimeNs > nowNs) return true;
        return nowNs - mScreenTimeNs <= kScreenFreshNs;
    }

    void recenterHead() {
        mHeadBias = mHead.conjugate();
        mHeadBiasValid = true;
    }

    void recenterScreen() {
        if (!mHaveScreen) return;
        mScreenBias = logicalScreen().conjugate();
        mScreenBiasValid = true;
    }

    // Armed only after the relative pose leaves the 10.5 degree deadband, so a
    // listener who then holds still recenters once instead of every window.
    bool considerStill(int64_t nowNs, Quat target) {
        if (!mArmed) {
            if (target.angularDistance(Quat{}) > kStillRadians) mArmed = true;
            mWindow.clear();
            return false;
        }
        mWindow.push_back({nowNs, target});
        while (!mWindow.empty() &&
               (nowNs - mWindow.front().t > mStillNs || mWindow.size() > 2000)) {
            mWindow.pop_front();
        }
        if (mWindow.size() < 2 || nowNs - mWindow.front().t < mStillNs) return false;
        for (const auto& sample : mWindow) {
            if (target.angularDistance(sample.q) > kStillRadians) return false;
        }
        return true;
    }

    static Quat stepToward(Quat from, Quat to, float maxRadians) {
        from = from.normalized();
        to = to.normalized();
        const float angle = from.angularDistance(to);
        if (!(maxRadians > 0.f) || angle <= maxRadians) return to;
        return slerp(from, to, maxRadians / angle);
    }

    static Quat slerp(Quat a, Quat b, float t) {
        float d = a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z;
        if (d < 0.f) {
            b = {-b.w, -b.x, -b.y, -b.z};
            d = -d;
        }
        if (d > 0.9995f) {
            return Quat{a.w + t * (b.w - a.w), a.x + t * (b.x - a.x), a.y + t * (b.y - a.y),
                        a.z + t * (b.z - a.z)}
                    .normalized();
        }
        const float theta = std::acos(std::min(1.f, d));
        const float s = std::sin(theta);
        const float w1 = std::sin((1.f - t) * theta) / s;
        const float w2 = std::sin(t * theta) / s;
        return Quat{w1 * a.w + w2 * b.w, w1 * a.x + w2 * b.x, w1 * a.y + w2 * b.y,
                    w1 * a.z + w2 * b.z}
                .normalized();
    }

    Quat mHead;
    Quat mScreen;
    Quat mHeadBias;
    Quat mScreenBias;
    Quat mOutput;
    float mDisplay = 0.f;
    int64_t mStillNs = kDefaultStillNs;
    int64_t mScreenTimeNs = 0;
    int64_t mLastHeadNs = 0;
    bool mHaveScreen = false;
    bool mHaveOutput = false;
    bool mHeadBiasValid = false;
    bool mScreenBiasValid = false;
    bool mWasAnchored = false;
    bool mArmed = false;
    bool mSlewing = false;
    bool mDisplayChanged = false;
    std::deque<Stamp> mWindow;
};

}  // namespace android::dap
