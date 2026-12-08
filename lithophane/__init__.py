"""透光浮雕生成引擎 (Lithophane Studio core).

模块划分::

    image_ops   图片读取、适配、亮度调整
    params      参数规格表 / 默认值 / 一键最佳匹配
    geometry    三种成型模式(平面/曲面/圆形)的网格生成
    threemf     3MF(OPC) 文件写入与严格校验
    preview     立体 / 平面 / 背光 三种预览渲染
    pipeline    串起以上步骤的一站式入口

坐标约定(非常重要)::

    * 世界坐标使用数学坐标: X 向右, Y 向上, Z 指向观察者(厚度方向)。
    * 所有亮度/厚度数组的第 0 行对应模型最下方一行(即 Y 最小处)。
      图像像素坐标(第 0 行在顶部)在读取时就被上下翻转, 只在外层显示时再翻回去。
    * 模型背面位于 Z=0, 正面位于 Z=thickness, 保证模型平放在打印床上。
"""

__version__ = "1.2.0"
__all__ = ["image_ops", "params", "geometry", "threemf", "preview", "pipeline"]
