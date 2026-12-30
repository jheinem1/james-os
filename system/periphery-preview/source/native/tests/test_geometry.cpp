#include "../src/periphery_geometry.h"
#include "../src/periphery_layout.h"
#include <cstdlib>
#include <iostream>
#include <random>

using namespace PeripheryGeometry;
int checks = 0;
void check(bool okay, const char *message)
{
    ++checks;
    if (!okay) { std::cerr << "FAIL: " << message << '\n'; std::exit(1); }
}
void near(double actual, double expected, const char *message, double tolerance = 1e-8)
{
    check(std::abs(actual - expected) <= tolerance, message);
}
void contained(const Transform &t, QSizeF size, QRectF output)
{
    check(t.position.x() >= output.left() - 1e-8 && t.position.y() >= output.top() - 1e-8,
          "top/left contained");
    check(t.position.x() + size.width() * t.scale <= output.right() + 1e-8
          && t.position.y() + size.height() * t.scale <= output.bottom() + 1e-8,
          "bottom/right contained");
    near(t.scale, scaleFor(t.focusAnchor, output, size), "anchor controls scale");
    check(output.adjusted(-1e-8, -1e-8, 1e-8, 1e-8).contains(t.focusAnchor), "anchor contained");
}
int main()
{
    const QRectF output(0, 0, 1600, 1000);
    near(scaleAt(output.center(), output), 1., "central focus full size");
    for (double x : {0., 160., 500., 800., 1100., 1440., 1600.}) {
        for (double y : {-1000., 0., 100., 500., 900., 1000., 2000.}) {
            near(scaleAt({x,y}, output), scaleAt({x,500}, output), "vertical movement never changes scale");
        }
    }
    for (const auto &anchor : {QPointF(0,500), QPointF(1600,500), QPointF(0,0), QPointF(1600,1000)}) {
        near(scaleAt(anchor, output), .20, "left/right sides and corners reach 20%");
    }
    for (double y : {0., 500., 1000.}) near(scaleAt({800,y}, output), 1., "center full size at every height");

    // Arbitrary origins, small/tall/giant windows, every corner, every grab.
    std::mt19937 generator(1977);
    std::uniform_real_distribution<double> fraction(0., 1.);
    for (const auto &bounds : {output, QRectF(-1920,120,1920,1080), QRectF(80,-720,800,720)}) {
        for (const auto &size : {QSizeF(540,510), QSizeF(800,1000), QSizeF(1600,1000),
                                 QSizeF(3200,2400), QSizeF(15000,12000), QSizeF(60,40)}) {
            for (int run = 0; run < 12; ++run) {
                auto t = placeAtCenter(bounds, size, bounds.center());
                const QPointF grab(size.width()*fraction(generator), size.height()*fraction(generator));
                auto pointer = t.position + grab*t.scale;
                const auto start = t;
                const auto startPointer = pointer;
                for (int step = 0; step < 400; ++step) {
                    // Large excursions saturate intent, then reverse immediately.
                    const QPointF next = pointer + QPointF(11.*std::sin(step*.09+run),
                                                            11.*std::cos(step*.07+run));
                    auto result = moveDrag(bounds, size, start, grab, startPointer, next);
                    contained(result.transform, size, bounds);
                    near(result.grabError, 0., "only intentional clamp moves grab");
                    near(QLineF(result.transform.position+grab*result.transform.scale,next).length(),
                         QLineF(QPointF(),result.constraintDelta).length(), "clamp honestly measures displacement");
                    // Smoothstep derivative <= 1.2/span. Only horizontal pointer
                    // motion can change scale, including along top/bottom boundaries.
                    const auto gain=[](double p,double a,double low,double high) {
                        return std::max(p>low ? (a-low)/(p-low) : 0., p<high ? (high-a)/(high-p) : 0.);
                    };
                    const double limit = 1.2 * std::abs(next.x()-pointer.x())*gain(startPointer.x(),start.focusAnchor.x(),bounds.left(),bounds.right())/(bounds.width()*.334375);
                    check(std::abs(result.transform.scale-t.scale) <= limit + 1e-8, "continuous scale bound");
                    t = result.transform; pointer = next;
                    if (step % 17 == 0) {
                        // Release, choose a fresh reachable grab, re-press without
                        // movement. No new scale/position/anchor is permitted.
                        const QPointF freshGrab(size.width()*.35, std::min(12.,size.height()/2.));
                        const QPointF freshPointer=t.position+freshGrab*t.scale;
                        const auto regrab=moveDrag(bounds,size,t,freshGrab,freshPointer,freshPointer);
                        near(regrab.transform.scale,t.scale,"stationary regrab scale");
                        near(QLineF(regrab.transform.position,t.position).length(),0.,"stationary regrab position");
                        near(QLineF(regrab.transform.focusAnchor,t.focusAnchor).length(),0.,"stationary regrab anchor");
                    }
                }
            }
        }
    }
    for (double x : {0., 160., 500., 800., 1100., 1440., 1600.}) {
        for (const auto &size : {QSizeF(540,510), QSizeF(3200,2400)}) {
            const auto start=placeAtCenter(output,size,{x,500});
            const QPointF grab(size.width()*.5,12), press=start.position+grab*start.scale;
            for (double y : {0., 1., 250., 500., 999., 1000.}) {
                const auto moved=moveDrag(output,size,start,grab,press,{press.x(),y});
                near(moved.transform.scale,start.scale,"pure vertical drag retains scale");
                contained(moved.transform,size,output);
            }
        }
    }
    // Zero-length interval at a physical edge remains finite and continuous.
    for (const auto &press : {QPointF(0,0), QPointF(1600,1000), QPointF(0,500), QPointF(800,1000)}) {
        auto edge=placeAtCenter(output,{540,510},output.center());
        const QPointF local=(press-edge.position)/edge.scale;
        const auto same=moveDrag(output,{540,510},edge,local,press,press);
        near(same.transform.scale,edge.scale,"exact-edge stationary scale");
        const QPointF inward=press+(output.center()-press)*1e-10;
        const auto moved=moveDrag(output,{540,510},edge,local,press,inward);
        check(std::isfinite(moved.transform.scale),"edge branch finite");
        near(moved.transform.scale,edge.scale,"exact-edge re-entry continuity");
    }
    // Out-of-range pointer motion does not alter the frozen edge map. Returning
    // to the first in-range pixel immediately moves the anchor inward.
    auto t=placeAtCenter(output,{540,510},output.center());
    const QPointF grab(190,12), press=t.position+grab*t.scale;
    auto out=moveDrag(output,{540,510},t,grab,press,{-10000,-10000});
    near(out.transform.focusAnchor.x(),0.,"saturate horizontal intent");
    near(out.transform.focusAnchor.y(),0.,"saturate vertical intent");
    auto back=moveDrag(output,{540,510},t,grab,press,{1,1});
    check(back.transform.focusAnchor.x()>0. && back.transform.focusAnchor.y()>0.,"immediate re-entry");
    auto restored=moveDrag(output,{540,510},t,grab,press,press);
    near(restored.transform.scale,t.scale,"exact reversal scale");
    near(QLineF(restored.transform.position,t.position).length(),0.,"exact reversal position");
    for (const auto &bounds : {output,QRectF(-1200,-100,1200,800)}) {
        for (double top : {0.,24.,28.,34.}) for (const auto &size : {QSizeF(540,510),QSizeF(1900,2200)}) {
            for (double x : {bounds.left(),bounds.left()+80.,bounds.center().x(),bounds.right()-80.,bounds.right()}) {
                auto initial=PeripheryLayout::place(bounds,size,{x,bounds.center().y()},top);
                for (double fraction : {.05,.5,.95}) {
                    const auto header=PeripheryLayout::header(initial,size,top,bounds);
                    const QPointF press(header.center().x(),header.top()+header.height()*fraction);
                    for (int i=0;i<=100;++i) {
                        const QPointF pointer(bounds.left()+bounds.width()*i/100.,bounds.top()+bounds.height()*i/100.);
                        const auto moved=PeripheryLayout::drag(bounds,size,top,initial,size.width()/2.,fraction,press,pointer);
                        const auto bar=PeripheryLayout::header(moved.transform,size,top,bounds);
                        check(bar.height()>=28.-1e-8,"titlebar stays usable");
                        check(bar.top()>=bounds.top()-1e-8 && bar.bottom()<=bounds.bottom()+1e-8,"titlebar contained");
                        check(moved.transform.position.y()+size.height()*moved.transform.scale<=bounds.bottom()+1e-8,"client bottom contained");
                        near(moved.grabError,0.,"decorated drag has only explicit clamp error");
                    }
                    const auto same=PeripheryLayout::drag(bounds,size,top,initial,size.width()/2.,fraction,press,press);
                    near(QLineF(same.transform.position,initial.position).length(),0.,"header stationary grab preserves position");
                    near(same.transform.scale,initial.scale,"header stationary grab preserves scale");
                }
                for (double y : {bounds.top(),bounds.center().y(),bounds.bottom()}) {
                    near(PeripheryLayout::scaleFor({x,y},bounds,size,top),initial.scale,"chrome never introduces vertical scaling");
                    check(PeripheryLayout::iconBand({x,y},bounds)==PeripheryLayout::iconBand({x,bounds.center().y()},bounds),"icon eligibility is horizontal only");
                }
            }
        }
    }
    // Resizing while containment leaves the pointer far outside the bar must
    // rebase the full displacement, not clamp it back into the bar.
    {
        const QSizeF resized(540,500);const double top=28.;
        const Transform t{{530,0},1.,{800,500}};
        const QPointF pointer(800,999);const auto bar=PeripheryLayout::header(t,resized,top,output);
        const double fraction=(pointer.y()-bar.y())/bar.height();
        const auto same=PeripheryLayout::drag(output,resized,top,t,270,fraction,pointer,pointer);
        near(QLineF(same.transform.position,t.position).length(),0.,"resize-clamped stationary rebase has no jump");
    }
    std::cout << "PASS " << checks << " geometry assertions\n";
}
