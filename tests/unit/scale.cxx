#ifdef HAVE_CONFIG_H
#include <config.h>
#endif

#include <vector>

#include <gtest/gtest.h>

#include "Scale.h"

TEST(Scale, fitKeepsAspectRatio)
{
  int w, h;

  fitSize(3024, 1964, 1920, 1080, &w, &h);
  EXPECT_EQ(h, 1080);
  EXPECT_EQ(w, 1662);

  fitSize(3024, 1964, 1000, 1000, &w, &h);
  EXPECT_EQ(w, 1000);
  EXPECT_EQ(h, 649);

  fitSize(3024, 1964, 0, 0, &w, &h);
  EXPECT_EQ(w, 1);
  EXPECT_EQ(h, 1);
}

TEST(Scale, pointerCoversWholeScreen)
{
  EXPECT_EQ(unscaleCoord(0, 1662, 3024), 0);
  EXPECT_EQ(unscaleCoord(1661, 1662, 3024), 3023);
  EXPECT_EQ(unscaleCoord(831, 1662, 3024), 1512);
  EXPECT_EQ(unscaleCoord(-5, 1662, 3024), 0);
  EXPECT_EQ(unscaleCoord(5000, 1662, 3024), 3023);
}

TEST(Scale, halfSizeAverages)
{
  const uint32_t src[4] = { 0x00000000, 0x00646464,
                            0x00c8c8c8, 0x00646464 };
  uint32_t dst = 0;

  scaleArea(src, 2, 2, 2, 1, 1, 0, 0, 1, 1, &dst, 1);
  EXPECT_EQ(dst, 0xff646464u);
}

// A partial redraw must produce exactly the same pixels as a full one,
// and must include every pixel that a change affects
TEST(Scale, partialUpdatesMatchFullRedraw)
{
  const int sw = 97, sh = 61;
  const int sizes[][2] = { { 53, 33 }, { 31, 20 }, { 97, 61 }, { 150, 94 } };
  std::vector<uint32_t> src(sw * sh);

  for (int i = 0; i < sw * sh; i++)
    src[i] = (i * 2654435761u) & 0x00ffffff;

  for (const auto& size : sizes) {
    int dw = size[0], dh = size[1];
    std::vector<uint32_t> before(dw * dh), after(dw * dh);

    scaleArea(src.data(), sw, sh, sw, dw, dh, 0, 0, dw, dh,
              before.data(), dw);

    std::vector<uint32_t> changed(src);
    for (int y = 17; y < 29; y++)
      for (int x = 40; x < 55; x++)
        changed[y * sw + x] ^= 0x00ffffff;

    scaleArea(changed.data(), sw, sh, sw, dw, dh, 0, 0, dw, dh,
              after.data(), dw);

    int x0, x1, y0, y1;
    scaleRange(40, 55, dw, sw, &x0, &x1);
    scaleRange(17, 29, dh, sh, &y0, &y1);

    std::vector<uint32_t> patched(before);
    scaleArea(changed.data(), sw, sh, sw, dw, dh, x0, y0, x1, y1,
              patched.data() + y0 * dw + x0, dw);

    EXPECT_EQ(patched, after) << dw << "x" << dh;
  }
}
