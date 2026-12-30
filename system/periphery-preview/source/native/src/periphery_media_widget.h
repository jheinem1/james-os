#pragma once

// A compact view of actual MPRIS state. This does not create or fake media data.
#include <core/rendertarget.h>
#include <core/renderviewport.h>
#include <opengl/glshader.h>
#include <opengl/glshadermanager.h>
#include <opengl/gltexture.h>

#include <QIcon>
#include <QImage>
#include <QPainter>
#include <QPainterPath>
#include <QString>
#include <cmath>
#include <limits>
#include <memory>

namespace PeripheryWidget {

struct Content {
    QIcon icon;
    QString title;
    QString playbackStatus;
    bool canToggle = false;
    bool pending = false;
    bool hovered = false;
    bool pressed = false;
};

// Keep one source of truth for painted size, placement, and input bounds.
inline QSize logicalSize() { return QSize(64, 64); }

inline QImage imageFor(const Content &content, qreal deviceScale = 1.)
{
    if (!std::isfinite(deviceScale) || deviceScale <= 0.) return {};
    const qreal side = std::ceil(logicalSize().width() * deviceScale);
    if (!std::isfinite(side) || side > std::numeric_limits<int>::max()) return {};
    QImage image(QSize{int(side), int(side)}, QImage::Format_ARGB32_Premultiplied);
    if (image.isNull()) return {};
    image.setDevicePixelRatio(deviceScale);
    image.fill(Qt::transparent);
    QPainter p(&image);
    p.setRenderHint(QPainter::Antialiasing);
    p.setRenderHint(QPainter::SmoothPixmapTransform);
    p.setClipRect(QRectF(QPointF(), QSizeF(logicalSize())));

    const bool actionable = content.canToggle && !content.pending;
    const bool pressed = content.pressed && actionable;
    const bool playing = content.playbackStatus == "Playing";
    // Hover changes the surface, not its bounds. The badge and status are not
    // separate buttons: all 64x64 pixels remain one click/drag target.
    const QColor border(pressed ? "#a1bdbd" : content.hovered ? "#819c9e" : "#52666d");
    const QColor surface(pressed ? "#1c3036" : content.hovered ? "#30474e" : "#253940");
    p.setPen(QPen(border, 1.));
    p.setBrush(surface);
    p.drawRoundedRect(QRectF(.5, .5, 63, 63), 8, 8);

    // App identity stays visible while paused, pending, or unavailable. This is
    // the real window icon, never synthetic album art or inferred branding.
    p.setPen(Qt::NoPen);
    p.setBrush(QColor("#1e3036"));
    p.drawRoundedRect(QRectF(6, 6, 22, 22), 5, 5);
    if (!content.icon.isNull()) {
        content.icon.paint(&p, QRect(9, 9, 16, 16), Qt::AlignCenter, QIcon::Normal, QIcon::Off);
    } else {
        // A neutral music-note fallback, not a made-up application identity.
        const QColor fallback("#a9bdc0");
        p.setPen(QPen(fallback, 1.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.drawLine(QPointF(18.5, 12), QPointF(18.5, 20));
        p.drawLine(QPointF(18.5, 12), QPointF(22, 13.5));
        p.setPen(Qt::NoPen);
        p.setBrush(fallback);
        p.drawEllipse(QRectF(12.5, 18, 6, 4.5));
    }

    // This small, static mark reports actual MPRIS state even during a command.
    // Filled = playing, hollow = paused, square = stopped; unknown stays blank.
    // It is deliberately not a progress bar or simulated audio visualization.
    p.setPen(Qt::NoPen);
    if (playing) {
        p.setBrush(QColor("#9ab9b3"));
        p.drawEllipse(QPointF(51, 14), 2.5, 2.5);
    } else if (content.playbackStatus == "Paused") {
        p.setPen(QPen(QColor("#84999e"), 1.));
        p.setBrush(Qt::NoBrush);
        p.drawEllipse(QPointF(51, 14), 2.5, 2.5);
    } else if (content.playbackStatus == "Stopped") {
        p.setBrush(QColor("#74898f"));
        p.drawRoundedRect(QRectF(49, 12, 4, 4), .5, .5);
    }

    // The large symbol is the action, not a claim of optimistic playback state.
    // Keep it away from the badge and nudge only this symbol on pointer press.
    p.save();
    if (pressed) p.translate(0, 1);
    p.setPen(Qt::NoPen);
    p.setBrush(content.pending ? QColor("#a9bec0")
                              : actionable ? QColor("#e0eae8") : QColor("#7a9096"));
    if (content.pending) {
        for (int i = 0; i < 3; ++i) p.drawEllipse(QPointF(24 + 8 * i, 40), 2., 2.);
    } else if (playing) {
        p.drawRoundedRect(QRectF(23, 30, 6, 20), 1.5, 1.5);
        p.drawRoundedRect(QRectF(35, 30, 6, 20), 1.5, 1.5);
    } else {
        QPainterPath triangle;
        triangle.moveTo(26, 29); triangle.lineTo(43, 40); triangle.lineTo(26, 51); triangle.closeSubpath();
        p.drawPath(triangle);
    }
    p.restore();
    return image;
}

class Texture
{
public:
    void setContent(const Content &content)
    {
        if (m_haveContent && m_content.icon.cacheKey() == content.icon.cacheKey()
            && m_content.title == content.title && m_content.playbackStatus == content.playbackStatus
            && m_content.canToggle == content.canToggle && m_content.pending == content.pending
            && m_content.hovered == content.hovered && m_content.pressed == content.pressed) return;
        m_content = content;
        m_haveContent = true;
        m_dirty = true;
    }

    // Call only while KWin's OpenGL context is current. The owner must also
    // destroy this object with that context current.
    bool paint(const KWin::RenderTarget &target, const KWin::RenderViewport &viewport,
               const QRectF &rect, const KWin::Region &deviceRegion, qreal opacity = 1.)
    {
        if (rect.isEmpty() || opacity <= 0.) return true;
        if (!target.framebuffer()) return false;
        if (m_dirty || !m_texture || m_deviceScale != viewport.scale()) {
            m_texture = KWin::GLTexture::upload(imageFor(m_content, viewport.scale()));
            if (!m_texture) return false;
            m_texture->setFilter(GL_LINEAR);
            m_texture->setWrapMode(GL_CLAMP_TO_EDGE);
            m_dirty = false;
            m_deviceScale = viewport.scale();
        }
        KWin::ShaderBinder binder(KWin::ShaderTrait::MapTexture | KWin::ShaderTrait::Modulate
                                  | KWin::ShaderTrait::TransformColorspace);
        auto *shader = binder.shader();
        if (!shader) return false;
        const GLboolean blending = glIsEnabled(GL_BLEND);
        GLint srcRgb, dstRgb, srcAlpha, dstAlpha, activeTexture, textureBinding;
        glGetIntegerv(GL_BLEND_SRC_RGB, &srcRgb); glGetIntegerv(GL_BLEND_DST_RGB, &dstRgb);
        glGetIntegerv(GL_BLEND_SRC_ALPHA, &srcAlpha); glGetIntegerv(GL_BLEND_DST_ALPHA, &dstAlpha);
        glGetIntegerv(GL_ACTIVE_TEXTURE, &activeTexture);
        glActiveTexture(GL_TEXTURE0);
        glGetIntegerv(GL_TEXTURE_BINDING_2D, &textureBinding);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        {
            const KWin::Rect pixels = KWin::RectF(rect).scaled(viewport.scale()).rounded();
            auto matrix = viewport.projectionMatrix();
            matrix.translate(pixels.x(), pixels.y());
            shader->setUniform(KWin::GLShader::Mat4Uniform::ModelViewProjectionMatrix, matrix);
            shader->setUniform(KWin::GLShader::IntUniform::Sampler, 0);
            shader->setUniform(KWin::GLShader::Vec4Uniform::ModulationConstant,
                               QVector4D(opacity, opacity, opacity, opacity));
            shader->setColorspaceUniforms(KWin::ColorDescription::sRGB, target.colorDescription(),
                                         KWin::RenderingIntent::Perceptual);
            m_texture->bind();
            m_texture->render(deviceRegion & target.transformedRect(), pixels.size(), true);
            m_texture->unbind();
        }
        glBindTexture(GL_TEXTURE_2D, textureBinding);
        glActiveTexture(activeTexture);
        glBlendFuncSeparate(srcRgb, dstRgb, srcAlpha, dstAlpha);
        if (!blending) glDisable(GL_BLEND);
        return true;
    }

private:
    Content m_content;
    bool m_haveContent = false;
    bool m_dirty = true;
    qreal m_deviceScale = 0.;
    std::unique_ptr<KWin::GLTexture> m_texture;
};

} // namespace PeripheryWidget
