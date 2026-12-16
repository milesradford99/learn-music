# learn-music

从一根振动的弦开始，学到能写一首钢琴曲、做完一首流行歌。中文，零基础。

每一级从上一级解决不了的问题出发，用一首经典曲子的具体片段，讲清当初的作曲者卡在哪、为什么会想到那个做法；然后把这个做法用在读者自己的作品上。一个 4 个音的动机贯穿全程，最后长成一首钢琴曲，再改编成一首流行歌。

- 范围与规则：[SCOPE.md](SCOPE.md)
- 路线图（44 级，6 幕）：[docs/roadmap.md](docs/roadmap.md)

## 状态
正在推进 v0.1（第一幕，8 级）。已完成网站脚手架、检查脚本与第 1 级「一根弦」垂直切片。

## 本地运行
```bash
npm install
npm run dev
```
生成离线音频：`npm run audio`（需要 Python 3 和 `ffmpeg`）。运行内容与规则检查：`npm run check`。构建静态站点：`npm run build`。页面冒烟检查：`npm run smoke`（先 build，首次需 `npx playwright install chromium`）。

## 需要什么
一台电脑和一个浏览器（用 MIDI 键盘时需要 Chrome 或 Edge）。有 MIDI 键盘或带 USB 的电钢琴更好，没有也能学完前三幕。

## 许可证
代码：[MIT](LICENSE)。课文、谱例和生成的音频：[CC BY 4.0](LICENSE-CONTENT)。

谱例只用公共版权作品，由本项目自己打谱；音频全部由本项目的谱例生成。有版权的作品只引用名字、时间点和和弦分析。

个人维护，尽力而为，不承诺回复时间。
