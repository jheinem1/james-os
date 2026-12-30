#pragma once
#include "periphery_geometry.h"

// Logical screen-space chrome. Client rendering/input retain the native transform.
namespace PeripheryLayout {
inline constexpr double titlebarMinimum = 28.;
inline constexpr double iconExtent = 48.;
inline bool iconBand(QPointF anchor, QRectF output)
{
    const double margin = output.width() * .02;
    return anchor.x() <= output.left() + margin || anchor.x() >= output.right() - margin;
}
inline double headerHeight(double scale, double nativeTop, QRectF output, bool chrome = true)
{
    return chrome ? std::min(output.height(), std::max(nativeTop * scale, titlebarMinimum)) : nativeTop * scale;
}
inline double scaleFor(QPointF anchor, QRectF output, QSizeF size, double nativeTop, bool chrome = true)
{
    double scale = PeripheryGeometry::scaleFor(anchor, output, size);
    if (chrome && nativeTop * scale < titlebarMinimum && size.height() > nativeTop) {
        scale = std::min(scale, std::max(.000001, (output.height() - std::min(titlebarMinimum, output.height())) / (size.height() - nativeTop)));
    }
    return scale;
}
inline QPointF contain(QPointF desired, QSizeF size, double scale, double nativeTop, QRectF output, bool chrome = true)
{
    const double extra = std::max(0., headerHeight(scale, nativeTop, output, chrome) - nativeTop * scale);
    return {std::clamp(desired.x(), output.left(), std::max(output.left(), output.right() - size.width()*scale)),
            std::clamp(desired.y(), output.top()+extra, std::max(output.top()+extra, output.bottom()-size.height()*scale))};
}
inline QRectF header(const PeripheryGeometry::Transform &t, QSizeF size, double nativeTop, QRectF output, bool chrome = true)
{
    const double height = headerHeight(t.scale,nativeTop,output,chrome);
    return {t.position.x(),t.position.y()+nativeTop*t.scale-height,size.width()*t.scale,height};
}
inline PeripheryGeometry::Transform place(QRectF output, QSizeF size, QPointF anchor, double nativeTop, bool chrome = true)
{
    anchor=PeripheryGeometry::containPoint(anchor,output);
    const double scale=scaleFor(anchor,output,size,nativeTop,chrome);
    return {contain(anchor-QPointF(size.width(),size.height())*(scale/2.),size,scale,nativeTop,output,chrome),scale,anchor};
}
inline PeripheryGeometry::DragResult drag(QRectF output, QSizeF size, double nativeTop,
    const PeripheryGeometry::Transform &start, double grabX, double headerFraction,
    QPointF startPointer, QPointF pointer, bool chrome = true)
{
    const QPointF anchor(PeripheryGeometry::mapDragAxis(pointer.x(),startPointer.x(),start.focusAnchor.x(),output.left(),output.right()),
                         PeripheryGeometry::mapDragAxis(pointer.y(),startPointer.y(),start.focusAnchor.y(),output.top(),output.bottom()));
    const double scale=scaleFor(anchor,output,size,nativeTop,chrome);
    const QPointF offset(grabX*scale,nativeTop*scale-headerHeight(scale,nativeTop,output,chrome)*(1.-headerFraction));
    const QPointF desired=pointer-offset;
    const QPointF position=contain(desired,size,scale,nativeTop,output,chrome);
    const QPointF delta=position-desired;
    return {{position,scale,anchor},delta,QLineF(position+offset-delta,pointer).length()};
}
}
