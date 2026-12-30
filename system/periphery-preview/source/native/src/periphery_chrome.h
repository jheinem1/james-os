#pragma once

// Compositor-owned drag surfaces. Bounds and input remain the caller's job.
#include <core/rendertarget.h>
#include <core/renderviewport.h>
#include <opengl/glshader.h>
#include <opengl/glshadermanager.h>
#include <opengl/gltexture.h>

#include <QFontMetrics>
#include <QIcon>
#include <QImage>
#include <QPainter>
#include <QSize>
#include <QString>
#include <algorithm>
#include <cmath>
#include <limits>
#include <memory>

namespace PeripheryChrome {

enum class Kind { Titlebar, Icon, MediaDetails };

struct Content {
    Kind kind = Kind::Titlebar;
    QSize size;
    QIcon icon;
    QString title;
    bool active = false;
    bool clean = false;
    QString subtitle;
};

inline void paintIcon(QPainter &p, const QIcon &icon, const QRect &rect, const QColor &foreground)
{
    if (rect.isEmpty()) return;
    if (!icon.isNull()) {
        icon.paint(&p, rect, Qt::AlignCenter, QIcon::Normal, QIcon::Off);
        return;
    }
    // A neutral window glyph, not a made-up application or action button.
    const qreal unit = std::min(rect.width(), rect.height()) / 16.;
    p.save();
    p.translate(rect.center().x() + .5, rect.center().y() + .5);
    p.scale(unit, unit);
    p.setBrush(Qt::NoBrush);
    p.setPen(QPen(foreground, 1.2));
    p.drawRoundedRect(QRectF(-6.5, -5.5, 13., 11.), 1.5, 1.5);
    p.drawLine(QPointF(-6.5, -2.), QPointF(6.5, -2.));
    p.restore();
}

// Exposed separately so raster appearance can be checked without a compositor.
// A titlebar is normally 28 logical pixels tall; an icon is normally 48 square.
// Never substitute fixed bounds here: image, paint, and hit target must agree.
inline QImage imageFor(const Content &content, qreal deviceScale = 1.)
{
    if (content.size.isEmpty() || !std::isfinite(deviceScale) || deviceScale <= 0.) return {};
    const qreal width = std::ceil(content.size.width() * deviceScale);
    const qreal height = std::ceil(content.size.height() * deviceScale);
    if (!std::isfinite(width) || !std::isfinite(height)
        || width > std::numeric_limits<int>::max() || height > std::numeric_limits<int>::max()) return {};
    QImage image(QSize(int(width), int(height)), QImage::Format_ARGB32_Premultiplied);
    if (image.isNull()) return {};
    image.setDevicePixelRatio(deviceScale);
    image.fill(Qt::transparent);
    QPainter p(&image);
    p.setRenderHint(QPainter::Antialiasing);
    p.setRenderHint(QPainter::TextAntialiasing);
    p.setClipRect(QRectF(QPointF(), QSizeF(content.size)));

    const qreal w = content.size.width();
    const qreal h = content.size.height();
    const QColor foreground(content.active ? "#e4eeec" : "#c6d4d5");
    const QColor border(content.active ? "#78979a" : "#526970");
    p.setPen(QPen(border, 1.));
    p.setBrush(QColor(content.active ? "#30474e" : "#26383f"));
    const qreal radius = std::min<qreal>(content.kind == Kind::Icon ? 7. : 4., std::min(w, h) / 2.);
    p.drawRoundedRect(QRectF(.5, .5, std::max(0., w - 1.), std::max(0., h - 1.)), radius, radius);

    if (content.kind == Kind::MediaDetails) {
        paintIcon(p, content.icon, QRect(12, 16, 24, 24), foreground);
        QFont font = p.font();font.setPixelSize(12);font.setWeight(QFont::Medium);p.setFont(font);
        const int textWidth=std::max(0,content.size.width()-58);
        p.setPen(foreground);
        p.drawText(QRectF(46,9,textWidth,23),Qt::AlignVCenter|Qt::AlignLeft|Qt::TextSingleLine,
                   QFontMetrics(font).elidedText(content.title.simplified(),Qt::ElideRight,textWidth));
        font.setPixelSize(10);font.setWeight(QFont::Normal);p.setFont(font);p.setPen(QColor("#9cb1b5"));
        p.drawText(QRectF(46,31,textWidth,18),Qt::AlignVCenter|Qt::AlignLeft|Qt::TextSingleLine,
                   QFontMetrics(font).elidedText(content.subtitle.simplified(),Qt::ElideRight,textWidth));
        return image;
    }

    if (content.kind == Kind::Icon) {
        const int side = std::max(0, std::min({32, content.size.width() - 12, content.size.height() - 12}));
        paintIcon(p, content.icon, QRect((content.size.width() - side) / 2,
                                       (content.size.height() - side) / 2, side, side), foreground);
        return image;
    }

    const int side = std::max(0, std::min({16, content.size.width() - 12, content.size.height() - 8}));
    const QRect iconRect(7, (content.size.height() - side) / 2, side, side);
    paintIcon(p, content.icon, iconRect, foreground);
    if (content.clean) {
        // A small grip survives at narrow widths without resembling controls.
        const qreal start = std::max<qreal>(iconRect.right() + 8., w - 17.);
        if (start + 7. <= w - 5. && h >= 12.) {
            p.setPen(Qt::NoPen);
            p.setBrush(QColor(content.active ? "#9cb4b7" : "#738d93"));
            for (int x = 0; x < 2; ++x)
                for (int y = 0; y < 3; ++y)
                    p.drawEllipse(QPointF(start + x * 5., h / 2. + (y - 1) * 4.), .8, .8);
        }
    } else {
        const int left = iconRect.right() + 7;
        const int textWidth = content.size.width() - left - 8;
        if (textWidth >= 20 && h >= 16.) {
            QFont font = p.font();
            font.setPixelSize(11);
            font.setWeight(content.active ? QFont::Medium : QFont::Normal);
            p.setFont(font);
            p.setPen(foreground);
            const QString caption = content.title.simplified();
            p.drawText(QRectF(left, 0., textWidth, h), Qt::AlignVCenter | Qt::AlignLeft | Qt::TextSingleLine,
                       QFontMetrics(font).elidedText(caption, Qt::ElideRight, textWidth));
        }
    }
    return image;
}

class Texture
{
public:
    void setContent(const Content &content)
    {
        if (m_haveContent && m_content.kind == content.kind && m_content.size == content.size
            && m_content.icon.cacheKey() == content.icon.cacheKey() && m_content.title == content.title
            && m_content.active == content.active && m_content.clean == content.clean
            && m_content.subtitle == content.subtitle) return;
        m_content = content;
        m_haveContent = true;
        m_dirty = true;
    }

    // Paint and destruction both require KWin's OpenGL context to be current.
    bool paint(const KWin::RenderTarget &target, const KWin::RenderViewport &viewport,
               const QRectF &rect, const KWin::Region &deviceRegion, qreal opacity = 1.)
    {
        if (rect.isEmpty() || opacity <= 0.) return true;
        const qreal scale = viewport.scale();
        if (!m_haveContent || !target.framebuffer() || !std::isfinite(opacity)
            || !std::isfinite(scale) || scale <= 0.) return false;

        // Capture before uploading too: GLTexture::upload can change bindings.
        GLState state;
        if (m_dirty || m_deviceScale != scale) {
            m_image = imageFor(m_content, scale);
            m_texture.reset();
            if (m_image.isNull()) return false;
            m_dirty = false;
            m_deviceScale = scale;
        }
        if (!m_texture) {
            m_texture = KWin::GLTexture::upload(m_image);
            if (!m_texture) return false;
            m_texture->setFilter(GL_LINEAR);
            m_texture->setWrapMode(GL_CLAMP_TO_EDGE);
        }
        KWin::ShaderBinder binder(KWin::ShaderTrait::MapTexture | KWin::ShaderTrait::Modulate
                                  | KWin::ShaderTrait::TransformColorspace);
        auto *shader = binder.shader();
        if (!shader) return false;
        const KWin::Rect pixels = KWin::RectF(rect).scaled(scale).rounded();
        if (pixels.isEmpty()) return true;
        auto matrix = viewport.projectionMatrix();
        matrix.translate(pixels.x(), pixels.y());
        shader->setUniform(KWin::GLShader::Mat4Uniform::ModelViewProjectionMatrix, matrix);
        shader->setUniform(KWin::GLShader::IntUniform::Sampler, 0);
        const float alpha = float(std::min<qreal>(opacity, 1.));
        shader->setUniform(KWin::GLShader::Vec4Uniform::ModulationConstant,
                           QVector4D(alpha, alpha, alpha, alpha));
        shader->setColorspaceUniforms(KWin::ColorDescription::sRGB, target.colorDescription(),
                                     KWin::RenderingIntent::Perceptual);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        m_texture->bind();
        m_texture->render(deviceRegion & target.transformedRect(), pixels.size(), true);
        m_texture->unbind();
        return true;
    }

private:
    // Restore caller state on every path, including upload or shader failure.
    struct GLState {
        GLState()
        {
            blending = glIsEnabled(GL_BLEND);
            glGetIntegerv(GL_BLEND_SRC_RGB, &srcRgb);
            glGetIntegerv(GL_BLEND_DST_RGB, &dstRgb);
            glGetIntegerv(GL_BLEND_SRC_ALPHA, &srcAlpha);
            glGetIntegerv(GL_BLEND_DST_ALPHA, &dstAlpha);
            glGetIntegerv(GL_ACTIVE_TEXTURE, &activeTexture);
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &textureBinding);
        }
        ~GLState()
        {
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, textureBinding);
            glActiveTexture(activeTexture);
            glBlendFuncSeparate(srcRgb, dstRgb, srcAlpha, dstAlpha);
            if (blending) glEnable(GL_BLEND);
            else glDisable(GL_BLEND);
        }
        GLboolean blending;
        GLint srcRgb, dstRgb, srcAlpha, dstAlpha, activeTexture, textureBinding;
    };

    Content m_content;
    bool m_haveContent = false;
    bool m_dirty = true;
    qreal m_deviceScale = 0.;
    QImage m_image;
    std::unique_ptr<KWin::GLTexture> m_texture;
};

} // namespace PeripheryChrome
