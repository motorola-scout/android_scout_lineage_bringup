// Host stand-in for the rotation-vector helper DapPrediction.h includes.
// Eigen's AngleAxis uses the same half-angle map as media::rotationVectorToQuaternion.
#pragma once

#include <Eigen/Geometry>

namespace android::media {

inline Eigen::Quaternionf rotationVectorToQuaternion(const Eigen::Vector3f& rotation) {
    const float theta = rotation.norm();
    if (theta < 1e-8f) return Eigen::Quaternionf::Identity();
    return Eigen::Quaternionf(Eigen::AngleAxisf(theta, rotation / theta));
}

}  // namespace android::media
