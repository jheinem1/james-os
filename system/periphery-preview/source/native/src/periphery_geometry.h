// Shared, side-effect-free geometry for the native effect and regression tests.
#pragma once

#include <QLineF>
#include <QPointF>
#include <QRectF>
#include <QSizeF>
#include <algorithm>
#include <cmath>

namespace PeripheryGeometry {

inline constexpr double minimumScale = .20;

struct Transform {
    QPointF position;
    double scale = 1.;
    // Logical placement intent, retained through edge clamps and new grabs.
    // It is not required to equal the final, contained visual frame center.
    QPointF focusAnchor;
};

struct DragResult {
    Transform transform;
    QPointF constraintDelta;
    double grabError = 0.;
};

inline QPointF containPoint(QPointF point, const QRectF &output)
{
    return {std::clamp(point.x(), output.left(), output.right()),
            std::clamp(point.y(), output.top(), output.bottom())};
}

// The middle 20% of the horizontal axis is full size at every height.
// Vertical movement changes placement only, never scale.
inline double scaleAt(QPointF anchor, const QRectF &output)
{
    const auto axis = [](double coordinate, double middle, double extent) {
        const double distance = std::max(0., std::abs(coordinate - middle) - extent * .1);
        // At 1600px: 160px focus half-width and 105px minimum-size edge band.
        const double span = extent * (.5 - .1 - .065625);
        return std::clamp(distance / span, 0., 1.);
    };
    const double t = axis(anchor.x(), output.center().x(), output.width());
    return 1. - (1. - minimumScale) * t * t * (3. - 2. * t);
}

inline double scaleFor(QPointF anchor, const QRectF &output, QSizeF size)
{
    // Oversized native windows must fit too, even when this requires <20%.
    return std::min({scaleAt(anchor, output), output.width() / size.width(),
                     output.height() / size.height()});
}

inline QPointF containFrame(QPointF desired, QSizeF size, double scale, const QRectF &output)
{
    return {std::clamp(desired.x(), output.left(),
                       std::max(output.left(), output.right() - size.width() * scale)),
            std::clamp(desired.y(), output.top(),
                       std::max(output.top(), output.bottom() - size.height() * scale))};
}

inline Transform placeAtCenter(const QRectF &output, QSizeF size, QPointF center)
{
    const QPointF anchor = containPoint(center, output);
    const double scale = scaleFor(anchor, output, size);
    const QPointF desired = anchor - QPointF(size.width(), size.height()) * (scale / 2.);
    return {containFrame(desired, size, scale, output), scale, anchor};
}

inline double mapDragAxis(double pointer, double startPointer, double startAnchor, double low, double high)
{
    pointer = std::clamp(pointer, low, high);
    if (pointer == startPointer) return startAnchor;
    if (pointer < startPointer) {
        return low + (pointer - low) * (startAnchor - low) / (startPointer - low);
    }
    return startAnchor + (pointer - startPointer) * (high - startAnchor) / (high - startPointer);
}

inline DragResult moveDrag(const QRectF &output, QSizeF size, const Transform &start,
                           QPointF localGrab, QPointF startPointer, QPointF pointer)
{
    // Each axis is a continuous map through three knots: low edge -> low
    // anchor, press point -> stored anchor, high edge -> high anchor. Freeze
    // it for the gesture; reversals retrace exactly and cannot accumulate drift.
    // Only the horizontal anchor affects scale; the vertical anchor is placement intent.
    const QPointF anchor(mapDragAxis(pointer.x(), startPointer.x(), start.focusAnchor.x(), output.left(), output.right()),
                         mapDragAxis(pointer.y(), startPointer.y(), start.focusAnchor.y(), output.top(), output.bottom()));
    const double scale = scaleFor(anchor, output, size);
    const QPointF desired = pointer - localGrab * scale;
    const QPointF position = containFrame(desired, size, scale, output);
    const QPointF delta = position - desired;
    // The numerical residual excludes the explicitly reported clamp. Actual
    // pointer-to-grab displacement is constraintDelta, not grabError.
    return {{position, scale, anchor}, delta,
            QLineF(position + localGrab * scale - delta, pointer).length()};
}

} // namespace PeripheryGeometry
