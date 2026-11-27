"""百炼各模型的内置系统音色表。

接口只认 voice id，音色列表本身没有 API，只能从官方音色文档落表。
表里是「能用」的集合，不是全集：复刻 / 设计音色不在其中，运营仍可在管理台手填。
"""

from __future__ import annotations


def _rows(*items: str) -> list[tuple[str, str, str]]:
    """`id|名字|lang`，一行一个音色，方便和官方文档对照。"""
    out: list[tuple[str, str, str]] = []
    for item in items:
        voice_id, name, lang = item.split("|")
        out.append((voice_id, name, lang))
    return out

QWEN_AUDIO_31_PLUS = _rows(
    "longanlingxin_v3.1|龙安灵心_v3.1|zh-CN", "xunanchuan_v3.1|许南川|zh-CN", "longanhuan_v3.1|龙安欢_v3.1|zh-CN", "longanfengyue_v3.1|龙安风悦_v3.1|zh-CN",
)

QWEN_AUDIO_31_FLASH = _rows(
    "longanhuan_v3.1|龙安欢_v3.1|zh-CN", "longanlingxin_v3.1|龙安灵心_v3.1|zh-CN", "longanfengyue_v3.1|龙安风悦_v3.1|zh-CN", "xunanchuan_v3.1|许南川|zh-CN",
    "yuxiaoyun_v3.1|于小云|zh-CN", "qiaoxiaojiao_v3.1|乔小娇|zh-CN", "xiaxiaochen_v3.1|夏小晨|zh-CN", "anmingyuan_v3.1|安明远|zh-CN",
    "wenhuaiqing_v3.1|温怀清|zh-CN", "anxiaolan_v3.1|安小岚|zh-CN", "xieshurou_v3.1|谢舒柔|zh-CN", "baiqinglan_v3.1|白清岚|zh-CN",
    "xuyuyuan_v3.1|许玉远|zh-CN", "anruorou_v3.1|安若柔|zh-CN", "wenhuaizhi_v3.1|闻怀之|zh-CN", "xiaoxingzhi_v3.1|萧行之|zh-CN",
    "guyunshu_v3.1|顾云舒|zh-CN", "huozhuoshi_v3.1|霍拙石|zh-CN", "yeqinghe_v3.1|叶清禾|zh-CN", "yunhuanhuan_v3.1|云欢欢|zh-CN",
    "xuxiaoqiao_v3.1|徐小俏|zh-CN", "baianran_v3.1|白安然|zh-CN", "xuyanchu_v3.1|许言初|zh-CN", "yezhiqing_v3.1|叶知晴|zh-CN",
    "andi_v3.1|安迪|zh-CN", "anyuqing_v3.1|安语晴|zh-CN", "linxiaoling_v3.1|林小灵|zh-CN", "longfeifei_v3.1|龙菲菲_v3.1|zh-CN",
    "longjing_v3.1|龙婧_v3.1|zh-CN", "longqiang_v3.1|龙嫱_v3.1|zh-CN", "longyan_v3.1|龙颜_v3.1|zh-CN", "longxiaobai_v3.1|龙小白_v3.1|zh-CN",
    "longyue_v3.1|龙悦_v3.1|zh-CN", "longcheng_v3.1|龙橙_v3.1|zh-CN", "longlaotie_v3.1|龙老铁_v3.1|zh-CN", "longshao_v3.1|龙邵_v3.1|zh-CN",
    "longshu_v3.1|龙书_v3.1|zh-CN", "longze_v3.1|龙泽_v3.1|zh-CN", "longhao_v3.1|龙浩_v3.1|zh-CN", "longjin_v3.1|龙津_v3.1|zh-CN",
    "longnan_v3.1|龙楠_v3.1|zh-CN", "longshuo_v3.1|龙硕_v3.1|zh-CN", "longtian_v3.1|龙天_v3.1|zh-CN", "longxiaocheng_v3.1|龙小诚_v3.1|zh-CN",
    "longke_v3.1|龙可_v3.1|zh-CN", "loongbella_v3.1|Bella_v3.1|en-US", "Emily_v3.1|Emily|en-US", "Luna_v3.1|Luna|en-US",
    "Eric_v3.1|Eric|en-US", "Luca_v3.1|Luca|en-US", "Abby_v3.1|Abby|en-US", "Annie_v3.1|Annie|en-US",
    "Ava_v3.1|Ava|en-US", "Beth_v3.1|Beth|en-US", "Betty_v3.1|Betty|en-US", "Cally_v3.1|Cally|en-US",
    "Cindy_v3.1|Cindy|en-US", "Donna_v3.1|Donna|en-US", "Andy_v3.1|Andy|en-US", "Brian_v3.1|Brian|en-US",
    "David_v3.1|David|en-US", "longanyuanfei_v3.1|龙安元妃_v3.1|zh-CN", "longjielidou_v3.1|龙杰力豆_v3.1|zh-CN", "longanlingxi_v3.1|龙安灵希_v3.1|zh-CN",
    "longhuohuo_v3.1|龙火火_v3.1|zh-CN", "longyingtao_v3.1|龙应桃_v3.1|zh-CN", "longanya_v3.1|龙安雅_v3.1|zh-CN", "longwan_v3.1|龙婉_v3.1|zh-CN",
    "longxing_v3.1|龙星_v3.1|zh-CN", "longhua_v3.1|龙华_v3.1|zh-CN", "longhan_v3.1|龙寒_v3.1|zh-CN", "longanzhi_v3.1|龙安智_v3.1|zh-CN",
    "longzhe_v3.1|龙哲_v3.1|zh-CN", "longanyang_v3.1|龙安洋_v3.1|zh-CN", "libai_v3.1|李白_v3.1|zh-CN", "longling_v3.1|龙铃_v3.1|zh-CN",
    "longniuniu_v3.1|龙牛牛_v3.1|zh-CN", "longshanshan_v3.1|龙闪闪_v3.1|zh-CN", "longpaopao_v3.1|龙泡泡_v3.1|zh-CN", "loongstella_v3.1|loongstella_v3.1|en-US",
    "longyuan_v3.1|龙媛_v3.1|zh-CN", "longmiao_v3.1|龙妙_v3.1|zh-CN", "longsanshu_v3.1|龙三叔_v3.1|zh-CN", "longanli_v3.1|龙安莉_v3.1|zh-CN",
    "longanwen_v3.1|龙安温_v3.1|zh-CN", "longanlang_v3.1|龙安朗_v3.1|zh-CN", "longxiaoxia_v3.1|龙小夏_v3.1|zh-CN", "longanchong_v3.1|龙安冲_v3.1|zh-CN",
)

QWEN_AUDIO_30_PLUS = _rows(
    "longanlingxin|龙安灵心|zh-CN", "longanlufeng|龙安鲁风|zh-CN",
)

QWEN_AUDIO_30_FLASH = _rows(
    "longanfengyue|龙安风悦|zh-CN", "longanyuanfei|龙安元妃|zh-CN", "longanlingxi|龙安灵希|zh-CN", "longanxiaoxin|龙安小昕|zh-CN",
    "longanhuan_v3.6|龙安欢|zh-CN", "longjielidou_v3.6|龙杰力豆|zh-CN", "longpaopao_v3.6|龙泡泡|zh-CN", "longhuohuo_v3.6|龙火火|zh-CN",
    "longchuanshu_v3.6|龙川叔|zh-CN", "loongmary|loongmary|en-US", "loongeva_v3.6|loongeva|en-US", "loongjohn|loongJohn|en-US",
)

COSY_V3_FLASH = _rows(
    "longanyang|龙安洋|zh-CN", "longanhuan_v3|龙安欢（V3）|zh-CN", "longanhuan|龙安欢|zh-CN", "longhuhu_v3|龙呼呼|zh-CN",
    "longpaopao_v3|龙泡泡|zh-CN", "longjielidou_v3|龙杰力豆|zh-CN", "longxian_v3|龙仙|zh-CN", "longling_v3|龙铃|zh-CN",
    "longshanshan_v3|龙闪闪|zh-CN", "longniuniu_v3|龙牛牛|zh-CN", "longjiaxin_v3|龙嘉欣|zh-CN", "longjiayi_v3|龙嘉怡|zh-CN",
    "longanyue_v3|龙安粤|zh-CN", "longlaotie_v3|龙老铁|zh-CN", "longshange_v3|龙陕哥|zh-CN", "longanmin_v3|龙安闽|zh-CN",
    "loongkyong_v3|loongkyong|en-US", "loongriko_v3|Riko|en-US", "loongtomoka_v3|loongtomoka|en-US", "loongabby_v3|loongabby|en-US",
    "loongandy_v3|loongandy|en-US", "loongannie_v3|loongannie|en-US", "loongava_v3|loongava|en-US", "loongbeth_v3|loongbeth|en-US",
    "loongbetty_v3|loongbetty|en-US", "loongcally_v3|loongcally|en-US", "loongcindy_v3|loongcindy|en-US", "loongdavid_v3|loongdavid|en-US",
    "loongdonna_v3|loongdonna|en-US", "loongemily_v3|loongemily|en-US", "loongeric_v3|loongeric|en-US", "loongluna_v3|loongluna|en-US",
    "loongluca_v3|loongluca|en-US", "loongtomoya_v3|loongtomoya|en-US", "loongyuuna_v3|Yuuna|en-US", "loongyuuma_v3|Yuuma|en-US",
    "loongjihun_v3|Jihun|en-US", "loongindah_v3|loongindah|en-US", "longfei_v3|龙飞|zh-CN", "longyingxiao_v3|龙应笑|zh-CN",
    "longyingxun_v3|龙应询|zh-CN", "longyingjing_v3|龙应静|zh-CN", "longyingling_v3|龙应聆|zh-CN", "longyingtao_v3|龙应桃|zh-CN",
    "longxiaochun_v3|龙小淳|zh-CN", "longxiaoxia_v3|龙小夏|zh-CN", "longyumi_v3|YUMI|zh-CN", "longanyun_v3|龙安昀|zh-CN",
    "longanwen_v3|龙安温|zh-CN", "longanli_v3|龙安莉|zh-CN", "longanlang_v3|龙安朗|zh-CN", "longyingmu_v3|龙应沐|zh-CN",
    "longantai_v3|龙安台|zh-CN", "longhua_v3|龙华|zh-CN", "longcheng_v3|龙橙|zh-CN", "longze_v3|龙泽|zh-CN",
    "longzhe_v3|龙哲|zh-CN", "longyan_v3|龙颜|zh-CN", "longxing_v3|龙星|zh-CN", "longtian_v3|龙天|zh-CN",
    "longwan_v3|龙婉|zh-CN", "longqiang_v3|龙嫱|zh-CN", "longfeifei_v3|龙菲菲|zh-CN", "longhao_v3|龙浩|zh-CN",
    "longanrou_v3|龙安柔|zh-CN", "longhan_v3|龙寒|zh-CN", "longanzhi_v3|龙安智|zh-CN", "longanling_v3|龙安灵|zh-CN",
    "longanya_v3|龙安雅|zh-CN", "longanqin_v3|龙安亲|zh-CN", "longmiao_v3|龙妙|zh-CN", "longsanshu_v3|龙三叔|zh-CN",
    "longyuan_v3|龙媛|zh-CN", "longyue_v3|龙悦|zh-CN", "longxiu_v3|龙修|zh-CN", "longnan_v3|龙楠|zh-CN",
    "longwanjun_v3|龙婉君|zh-CN", "longyichen_v3|龙逸尘|zh-CN", "longlaobo_v3|龙老伯|zh-CN", "longlaoyi_v3|龙老姨|zh-CN",
    "longjiqi_v3|龙机器|zh-CN", "longhouge_v3|龙猴哥|zh-CN", "longdaiyu_v3|龙黛玉|zh-CN", "longanran_v3|龙安燃|zh-CN",
    "longanxuan_v3|龙安宣|zh-CN", "longshuo_v3|龙硕|zh-CN", "longshu_v3|龙书|zh-CN", "loongbella_v3|Bella3.0|en-US",
)

COSY_V3_PLUS = _rows(
    "longanyang|龙安洋|zh-CN", "longanhuan|龙安欢|zh-CN",
)

COSY_V2 = _rows(
    "longyingxiao|龙应笑|zh-CN", "longjiqi|龙机器|zh-CN", "longhouge|龙猴哥|zh-CN", "longjixin|龙机心|zh-CN",
    "longanyue|龙安粤|zh-CN", "longshange|龙陕哥|zh-CN", "longanmin|龙安敏|zh-CN", "longdaiyu|龙黛玉|zh-CN",
    "longgaoseng|龙高僧|zh-CN", "longanli|龙安莉|zh-CN", "longanlang|龙安朗|zh-CN", "longanwen|龙安温|zh-CN",
    "longanyun|龙安昀|zh-CN", "longyumi_v2|YUMI|zh-CN", "longxiaochun_v2|龙小淳|zh-CN", "longxiaoxia_v2|龙小夏|zh-CN",
    "longyichen|龙逸尘|zh-CN", "longwanjun|龙婉君|zh-CN", "longlaobo|龙老伯|zh-CN", "longlaoyi|龙老姨|zh-CN",
    "longbaizhi|龙白芷|zh-CN", "longsanshu|龙三叔|zh-CN", "longxiu_v2|龙修|zh-CN", "longmiao_v2|龙妙|zh-CN",
    "longyue_v2|龙悦|zh-CN", "longnan_v2|龙楠|zh-CN", "longyuan_v2|龙媛|zh-CN", "longanqin|龙安亲|zh-CN",
    "longanya|龙安雅|zh-CN", "longanshuo|龙安朔|zh-CN", "longanling|龙安灵|zh-CN", "longanzhi|龙安智|zh-CN",
    "longanrou|龙安柔|zh-CN", "longqiang_v2|龙嫱|zh-CN", "longhan_v2|龙寒|zh-CN", "longxing_v2|龙星|zh-CN",
    "longhua_v2|龙华|zh-CN", "longwan_v2|龙婉|zh-CN", "longcheng_v2|龙橙|zh-CN", "longfeifei_v2|龙菲菲|zh-CN",
    "longxiaocheng_v2|龙小诚|zh-CN", "longzhe_v2|龙哲|zh-CN", "longyan_v2|龙颜|zh-CN", "longtian_v2|龙天|zh-CN",
    "longze_v2|龙泽|zh-CN", "longshao_v2|龙邵|zh-CN", "longhao_v2|龙浩|zh-CN", "kabuleshen_v2|龙深|zh-CN",
    "longhuhu|龙呼呼|zh-CN", "longanpei|龙安培|zh-CN", "longwangwang|龙汪汪|zh-CN", "longpaopao|龙泡泡|zh-CN",
    "longshanshan|龙闪闪|zh-CN", "longniuniu|龙牛牛|zh-CN", "longyingmu|龙应沐|zh-CN", "longyingxun|龙应询|zh-CN",
    "longyingcui|龙应催|zh-CN", "longyingda|龙应答|zh-CN", "longyingjing|龙应静|zh-CN", "longyingyan|龙应严|zh-CN",
    "longyingtian|龙应甜|zh-CN", "longyingbing|龙应冰|zh-CN", "longyingtao|龙应桃|zh-CN", "longyingling|龙应聆|zh-CN",
    "longanran|龙安燃|zh-CN", "longanxuan|龙安宣|zh-CN", "longanchong|龙安冲|zh-CN", "longanping|龙安萍|zh-CN",
    "longjielidou_v2|龙杰力豆|zh-CN", "longling_v2|龙铃|zh-CN", "longke_v2|龙可|zh-CN", "longxian_v2|龙仙|zh-CN",
    "longlaotie_v2|龙老铁|zh-CN", "longjiayi_v2|龙嘉怡|zh-CN", "longtao_v2|龙桃|zh-CN", "longfei_v2|龙飞|zh-CN",
    "libai_v2|李白|zh-CN", "longjin_v2|龙津|zh-CN", "longshu_v2|龙书|zh-CN", "loongbella_v2|Bella2.0|en-US",
    "longshuo_v2|龙硕|zh-CN", "longxiaobai_v2|龙小白|zh-CN", "longjing_v2|龙婧|zh-CN", "loongstella_v2|loongstella|en-US",
    "loongyuuna_v2|loongyuuna|en-US", "loongyuuma_v2|loongyuuma|en-US", "loongjihun_v2|loongjihun|en-US", "loongeva_v2|loongeva|en-US",
    "loongbrian_v2|loongbrian|en-US", "loongluna_v2|loongluna|en-US", "loongluca_v2|loongluca|en-US", "loongemily_v2|loongemily|en-US",
    "loongeric_v2|loongeric|en-US", "loongabby_v2|loongabby|en-US", "loongannie_v2|loongannie|en-US", "loongandy_v2|loongandy|en-US",
    "loongava_v2|loongava|en-US", "loongbeth_v2|loongbeth|en-US", "loongbetty_v2|loongbetty|en-US", "loongcindy_v2|loongcindy|en-US",
    "loongcally_v2|loongcally|en-US", "loongdavid_v2|loongdavid|en-US", "loongdonna_v2|loongdonna|en-US", "loongkyong_v2|loongkyong|en-US",
    "loongtomoka_v2|loongtomoka|en-US", "loongtomoya_v2|loongtomoya|en-US",
)

QWEN3_FLASH = _rows(
    "Cherry|芊悦|zh-CN", "Serena|苏瑶|zh-CN", "Ethan|晨煦|zh-CN", "Chelsie|千雪|zh-CN",
    "Momo|茉兔|zh-CN", "Vivian|十三|zh-CN", "Moon|月白|zh-CN", "Maia|四月|zh-CN",
    "Kai|凯|zh-CN", "Nofish|不吃鱼|zh-CN", "Bella|萌宝|zh-CN", "Jennifer|詹妮弗|en-US",
    "Ryan|甜茶|en-US", "Katerina|卡捷琳娜|en-US", "Aiden|艾登|en-US", "Eldric Sage|沧明子|zh-CN",
    "Mia|乖小妹|zh-CN", "Mochi|沙小弥|zh-CN", "Bellona|燕铮莺|zh-CN", "Vincent|田叔|zh-CN",
    "Bunny|萌小姬|zh-CN", "Neil|阿闻|zh-CN", "Elias|墨讲师|zh-CN", "Arthur|徐大爷|zh-CN",
    "Nini|邻家妹妹|zh-CN", "Seren|小婉|zh-CN", "Pip|顽屁小孩|zh-CN", "Stella|少女阿月|zh-CN",
    "Bodega|博德加|en-US", "Sonrisa|索尼莎|en-US", "Alek|阿列克|en-US", "Dolce|多尔切|en-US",
    "Sohee|素熙|en-US", "Ono Anna|小野杏|en-US", "Lenn|莱恩|en-US", "Emilien|埃米尔安|en-US",
    "Andre|安德雷|en-US", "Radio Gol|拉迪奥·戈尔|en-US", "Jada|上海-阿珍|zh-CN", "Dylan|北京-晓东|zh-CN",
    "Li|南京-老李|zh-CN", "Marcus|陕西-秦川|zh-CN", "Roy|闽南-阿杰|zh-CN", "Peter|天津-李彼得|zh-CN",
    "Sunny|四川-晴儿|zh-CN", "Eric|四川-程川|zh-CN", "Rocky|粤语-阿强|zh-CN", "Kiki|粤语-阿清|zh-CN",
)


# cosyvoice-v3.5 只有复刻 / 设计音色，没有系统音色。
MODEL_VOICES: dict[str, list[tuple[str, str, str]]] = {
    "qwen-audio-3.1-tts-plus": QWEN_AUDIO_31_PLUS,
    "qwen-audio-3.1-tts-flash": QWEN_AUDIO_31_FLASH,
    "qwen-audio-3.0-tts-plus": QWEN_AUDIO_30_PLUS,
    "qwen-audio-3.0-tts-flash": QWEN_AUDIO_30_FLASH,
    "cosyvoice-v3-flash": COSY_V3_FLASH,
    "cosyvoice-v3-plus": COSY_V3_PLUS,
    "cosyvoice-v2": COSY_V2,
    "cosyvoice-v3.5-flash": [],
    "cosyvoice-v3.5-plus": [],
    "qwen3-tts-flash": QWEN3_FLASH,
}
