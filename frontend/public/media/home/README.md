# 首页大屏视觉素材

免费商用素材，风格统一为深蓝科技 / 物流枢纽主题（授权：Pixabay Content License / StockCake 免费使用）。

| 文件 | 来源 | 说明 |
| --- | --- | --- |
| `home-video-port-aerial.mp4` | Pixabay #141044（视频直链 `https://cdn.pixabay.com/video/2022/11/30/141044-776768266_large.mp4`） | 集装箱港口航拍，1920×1080，**主视觉背景视频**（静音循环，叠加深蓝渐变遮罩） |
| `home-poster-future-logistics-hub.jpg` | StockCake "Future Logistics Hub"（`https://images.stockcake.com/public/a/4/b/a4bb6b4b-19c3-4a52-8dc2-e103e66e7b43/future-logistics-hub-stockcake.jpg`） | 未来物流枢纽概念图，1024×1024，**视频封面图 + 右侧图片素材位** |

切换默认素材：修改 `frontend/src/views/home/index.vue` 中的 `HOME_VIDEO_URL` 与 `HOME_POSTER_URL`。
用户偏好减少动效（`prefers-reduced-motion: reduce`）时隐藏背景视频，保留渐变遮罩与右侧图片素材位。
